"""Local-only project editor and sequential video export queue."""

from __future__ import annotations

import argparse
import io
import json
import queue
import re
import shutil
import subprocess
import threading
import os
import signal
import sys
import time
import traceback
import uuid
import webbrowser
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from PIL import Image, ImageOps, UnidentifiedImageError

from .clips import clip_path, normalize, preview as clip_preview
from .storyboard import scene_at
from .renderer import audio_duration, ffmpeg_available, render_video
from .scene_export import scene_plan_txt
from .smart_prompts import generate, import_plan
from .storyboard import VISUALS, make_project, total_duration
from .subtitles import retime_existing_scenes
from .timing import align_scenes_to_pauses, detect_pauses
from .visuals import render_frame


ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "user_data"
PROJECTS = DATA / "projects"
AUDIO = DATA / "audio"
IMAGES = DATA / "images"
EXPORTS = DATA / "exports"
DEMO_SCRIPT = ("Una gota de agua aparece sobre una hoja al amanecer.\n\n"
               "El sol calienta la superficie y parte del agua se evapora.\n\n"
               "Más arriba, el vapor se enfría y forma pequeñas gotas dentro de una nube.\n\n"
               "Al unirse, algunas gotas caen en forma de lluvia.")
UI = ROOT / "web" / "index.html"
ID_RE = re.compile(r"^[a-f0-9]{12}$")
MAX_SCRIPT = 150_000
MAX_AUDIO = 180 * 1024 * 1024
MAX_IMAGE = 20 * 1024 * 1024
MAX_SRT = 3 * 1024 * 1024


def ensure_directories():
    for path in (PROJECTS, AUDIO, IMAGES, EXPORTS):
        path.mkdir(parents=True, exist_ok=True)


def project_path(project_id: str) -> Path:
    if not ID_RE.fullmatch(project_id):
        raise ValueError("Identificador de proyecto inválido")
    return PROJECTS / f"{project_id}.json"


def load_project(project_id: str) -> dict:
    path = project_path(project_id)
    if not path.exists():
        raise FileNotFoundError("Proyecto no encontrado")
    return json.loads(path.read_text(encoding="utf-8"))


def save_project(project: dict):
    path = project_path(project["id"])
    tmp = path.with_suffix(f".{uuid.uuid4().hex}.new")
    tmp.write_text(json.dumps(project,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(path)


class RenderQueue:
    def __init__(self):
        self.jobs: dict[str,dict] = {}
        self.pending = queue.Queue()
        self.cancelled = set()
        self.lock = threading.Lock()
        self.worker = threading.Thread(target=self._work,daemon=True)
        self.worker.start()

    def submit(self,project_id: str,resolution: str,fps: int):
        if resolution not in ("640x360","960x540","1280x720","1920x1080"):
            raise ValueError("Resolución no permitida")
        if fps not in (24,30):
            raise ValueError("FPS no permitido")
        with self.lock:
            if any(j["project_id"]==project_id and j["status"] in ("en cola","renderizando","cancelando") for j in self.jobs.values()):
                raise ValueError("Este proyecto ya está en cola o renderizándose.")
            project=load_project(project_id)
            if project.get("audio_file"):
                track=AUDIO/f"{project['id']}{project['audio_file']}"
                actual=audio_duration(track)
                difference=abs(total_duration(project)-actual)
                if difference>.5:
                    raise ValueError(
                        f"Las escenas duran {total_duration(project):.1f} s, pero la narración dura "
                        f"{actual:.1f} s (desfase de {difference:.1f} s). "
                        "Usa 'Igualar duración al audio' antes de exportar para no cortar la voz."
                    )
            job_id=uuid.uuid4().hex[:12]
            clean=re.sub(r"[^a-z0-9_-]+","-",project["title"].lower())[:44].strip("-") or "video"
            path=EXPORTS/f"{job_id}_{clean}.mp4"
            self.jobs[job_id]={
                "id":job_id,"project_id":project_id,"title":project["title"],
                "status":"en cola","progress":0,"eta_seconds":None,"error":None,
                "created_at":datetime.now(timezone.utc).isoformat(),
                "resolution":resolution,"fps":fps,"download":None,"report":None,
                "output_path":str(path),
            }
        self.pending.put(job_id)
        return self.get(job_id)

    def get(self,job_id: str):
        with self.lock:
            job=self.jobs.get(job_id)
            if not job:
                raise FileNotFoundError("Trabajo no encontrado")
            return {k:v for k,v in job.items() if k!="output_path"}

    def list(self):
        with self.lock:
            return [{k:v for k,v in job.items() if k!="output_path"} for job in self.jobs.values()]

    def clear_history(self) -> int:
        """Forget finished/failed jobs without deleting exported video files."""
        with self.lock:
            completed=[key for key,job in self.jobs.items() if job["status"] in ("terminado","error","cancelado")]
            for key in completed:
                del self.jobs[key]
            return len(completed)

    def delete_project(self,project_id: str):
        """Remove a project record, keeping source audio and rendered MP4s."""
        path=project_path(project_id)
        with self.lock:
            if any(job["project_id"]==project_id and job["status"] in ("en cola","renderizando","cancelando")
                   for job in self.jobs.values()):
                raise ValueError("No puedes borrar un proyecto mientras se está exportando o está en cola")
            if not path.is_file():
                raise FileNotFoundError("Proyecto no encontrado")
            path.unlink()

    def cancel(self, job_id):
        with self.lock:
            job=self.jobs.get(job_id)
            if not job: raise FileNotFoundError("Trabajo no encontrado")
            if job["status"]=="en cola":
                job.update(status="cancelado",eta_seconds=None)
            elif job["status"]=="renderizando":
                self.cancelled.add(job_id)
                job.update(status="cancelando",eta_seconds=None)

    @staticmethod
    def _stop_tree(proc):
        # Kill the whole render tree, including encoder and clip decoders.
        if os.name=="nt":
            subprocess.run(["taskkill","/PID",str(proc.pid),"/T","/F"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)
        else:
            try: os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError: pass
        if proc.poll() is None: proc.kill()
        proc.wait(timeout=10)

    def _work(self):
        while True:
            job_id=self.pending.get()
            proc=None
            config_path=None
            partial=None
            try:
                with self.lock:
                    job=self.jobs.get(job_id)
                    if not job or job["status"]=="cancelado": continue
                    job["status"]="renderizando"
                project=load_project(job["project_id"])
                width,height=map(int,job["resolution"].split("x"))
                audio_path=AUDIO/f"{project['id']}{project['audio_file']}" if project.get("audio_file") else None
                final=Path(job["output_path"])
                partial=final.with_suffix(".partial.mp4")
                config_path=final.with_suffix(".render.json")
                log_path=final.with_suffix(".log")
                config_path.write_text(json.dumps(dict(project=project,output=str(partial),width=width,height=height,fps=job["fps"],audio_path=str(audio_path) if audio_path else None)),encoding="utf-8")
                messages=queue.Queue()
                with log_path.open("wb") as log:
                    proc=subprocess.Popen([sys.executable,"-u","-m","d1_psystem.render_worker",str(config_path)],cwd=ROOT,stdout=subprocess.PIPE,stderr=log,text=True,encoding="utf-8",errors="replace",start_new_session=os.name!="nt",creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name=="nt" else 0)
                    def consume(stream=proc.stdout, out=messages):
                        try:
                            for line in stream: out.put(line)
                        finally: out.put(None)
                    threading.Thread(target=consume,daemon=True).start()
                    last=time.monotonic(); report=None
                    while True:
                        with self.lock:
                            if job_id in self.cancelled: raise RuntimeError("Cancelado por el usuario")
                        try: line=messages.get(timeout=1)
                        except queue.Empty:
                            if time.monotonic()-last>180:
                                raise RuntimeError(f"Sin progreso durante 180 s. Última escena: {job.get('scene','inicio')}. Consulta {log_path.name}")
                            continue
                        if line is None: break
                        msg=json.loads(line); last=time.monotonic()
                        if "error" in msg: raise RuntimeError(msg["error"])
                        if "report" in msg: report=msg["report"]
                        else:
                            with self.lock: job.update(msg)
                    if proc.wait(timeout=15)!=0 or not report: raise RuntimeError(f"Motor interrumpido. Consulta {log_path.name}")
                with self.lock:
                    if job_id in self.cancelled: raise RuntimeError("Cancelado por el usuario")
                    partial.replace(final)
                    report["output"]=str(final)
                    job.update(status="terminado",progress=100,eta_seconds=0,report=report,download=f"/api/download?id={job_id}")
            except Exception as exc:
                if proc is not None:
                    try: self._stop_tree(proc)
                    except Exception: traceback.print_exc()
                traceback.print_exc()
                with self.lock:
                    if job_id in self.jobs:
                        self.jobs[job_id].update(status="cancelado" if job_id in self.cancelled else "error",error=str(exc)[:700],eta_seconds=None)
            finally:
                for item in (config_path,partial):
                    if item:
                        try: item.unlink(missing_ok=True)
                        except OSError: traceback.print_exc()
                with self.lock: self.cancelled.discard(job_id)
                self.pending.task_done()


JOBS=RenderQueue()


class Handler(BaseHTTPRequestHandler):
    server_version="D1-Psystem/1.0"

    def log_message(self, fmt, *args):
        print("[D1-Psystem] "+fmt%args)

    def send_body(self,content: bytes,content_type="application/json",status=200,name=None):
        self.send_response(status)
        self.send_header("Content-Type",content_type)
        self.send_header("Content-Length",str(len(content)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        if name:
            self.send_header("Content-Disposition",f'attachment; filename="{name}"')
        self.end_headers()
        self.wfile.write(content)

    def json_response(self,value,status=200):
        self.send_body(json.dumps(value,ensure_ascii=False).encode("utf-8"),status=status)

    def input_json(self):
        length=int(self.headers.get("Content-Length","0"))
        if not 0<length<=MAX_SCRIPT*8:
            raise ValueError("Petición vacía o demasiado grande")
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def parameters(self):
        return parse_qs(urlsplit(self.path).query)

    def param(self,key):
        return self.parameters().get(key,[""])[0]

    def do_GET(self):
        path=urlsplit(self.path).path
        try:
            if path in ("/","/index.html"):
                return self.send_body(UI.read_bytes(),"text/html; charset=utf-8")
            if path=="/api/system":
                return self.json_response({"version":"1.0","ffmpeg_available":ffmpeg_available(),"mode":"local", "queue":"secuencial"})
            if path=="/api/projects":
                projects=[]
                for p in PROJECTS.glob("*.json"):
                    try:
                        v=json.loads(p.read_text(encoding="utf-8"))
                        projects.append({"id":v["id"],"title":v["title"],"duration":round(total_duration(v),1),
                                         "scenes":len(v["scenes"]),"has_audio":bool(v.get("audio_file")),"created_at":v.get("created_at","")})
                    except (ValueError,KeyError):
                        continue
                return self.json_response(sorted(projects,key=lambda p:p["created_at"],reverse=True))
            if path=="/api/project":
                return self.json_response(load_project(self.param("id")))
            if path=="/api/project/scenes.txt":
                project=load_project(self.param("id"))
                body=scene_plan_txt(project).encode("utf-8-sig")
                return self.send_body(body,"text/plain; charset=utf-8",name=f"D1_Escenas_{project['id']}.txt")
            if path=="/api/audio":
                project=load_project(self.param("id"))
                ext=project.get("audio_file")
                if not ext:
                    raise FileNotFoundError("Este proyecto todavía no tiene audio")
                file=AUDIO/f"{project['id']}{ext}"
                if not file.is_file():
                    raise FileNotFoundError("No se encontró el audio importado")
                size=file.stat().st_size
                start,end=0,size-1
                status=200
                requested=self.headers.get("Range", "")
                if requested:
                    match=re.fullmatch(r"bytes=(\d*)-(\d*)",requested.strip())
                    if not match or (not match.group(1) and not match.group(2)):
                        return self.send_body(b"Rango invalido", "text/plain", 416)
                    if not match.group(1):
                        start=max(0,size-int(match.group(2)))
                    else:
                        start=int(match.group(1))
                        end=min(size-1,int(match.group(2))) if match.group(2) else size-1
                    if start>=size or end<start:
                        return self.send_body(b"Rango invalido", "text/plain", 416)
                    status=206
                mime={".mp3":"audio/mpeg",".wav":"audio/wav",".m4a":"audio/mp4",
                      ".ogg":"audio/ogg",".flac":"audio/flac"}.get(ext,"application/octet-stream")
                self.send_response(status)
                self.send_header("Content-Type",mime)
                self.send_header("Content-Length",str(end-start+1))
                self.send_header("Accept-Ranges","bytes")
                self.send_header("Cache-Control","no-store")
                if status==206:
                    self.send_header("Content-Range",f"bytes {start}-{end}/{size}")
                self.end_headers()
                with file.open("rb") as handle:
                    handle.seek(start)
                    remaining=end-start+1
                    while remaining:
                        data=handle.read(min(1024*1024,remaining))
                        if not data:
                            break
                        self.wfile.write(data)
                        remaining-=len(data)
                return
            if path=="/api/preview":
                project=load_project(self.param("id"))
                time_second=float(self.param("time") or "0")
                scene, local_t, _ = scene_at(project,time_second)
                clip=clip_path(project,scene)
                img=clip_preview(clip,local_t,960,540,scene["video_duration"]) if clip else render_frame(project,time_second,960,540)
                buffer=io.BytesIO()
                img.save(buffer,format="PNG",optimize=True)
                return self.send_body(buffer.getvalue(),"image/png")
            if path=="/api/jobs":
                return self.json_response(JOBS.list())
            if path=="/api/job":
                return self.json_response(JOBS.get(self.param("id")))
            if path=="/api/download":
                id_=self.param("id")
                job=JOBS.get(id_)
                if job["status"]!="terminado":
                    raise ValueError("El video todavía no está listo")
                path_=Path(JOBS.jobs[id_]["output_path"])
                return self.send_body(path_.read_bytes(),"video/mp4",name=path_.name)
            return self.json_response({"error":"Ruta no encontrada"},404)
        except (ValueError,KeyError,json.JSONDecodeError,FileNotFoundError) as exc:
            return self.json_response({"error":str(exc)},400)
        except Exception as exc:
            return self.json_response({"error":f"Error interno: {exc}"},500)

    def do_POST(self):
        path=urlsplit(self.path).path
        try:
            if path=="/api/prompts/batch":
                data=self.input_json(); project=load_project(str(data['id']))
                indices=data['indices']
                if not isinstance(indices,list) or not 1<=len(indices)<=8 or len(set(indices))!=len(indices) or any(type(i)!=int or not 0<=i<len(project['scenes']) for i in indices):
                    raise ValueError('Lote inválido')
                snapshot=[(s['id'],s['text']) for s in project['scenes']]
                results=generate(project,indices,str(data.get('key','')),str(data.get('model','')))
                project=load_project(project['id'])
                if snapshot!=[(s['id'],s['text']) for s in project['scenes']]: raise ValueError('El proyecto cambió durante la generación.')
                for i,update in results.items(): project['scenes'][i].update(update)
                save_project(project)
                return self.json_response(project)
            if path=="/api/prompts/import":
                data=self.input_json(); project=load_project(str(data['id']))
                import_plan(project,str(data['txt'])); save_project(project)
                return self.json_response(project)
            if path=="/api/project/new":
                data=self.input_json()
                requested_scenes=data.get("scene_count")
                project=make_project(str(data.get("title","")),str(data.get("script",""))[:MAX_SCRIPT],
                    float(data.get("duration_seconds",480)),
                    scene_count=int(requested_scenes) if requested_scenes is not None else None)
                save_project(project)
                return self.json_response(project,201)
            if path=="/api/example":
                self.input_json()
                project=make_project("Ejemplo: el viaje de una gota",DEMO_SCRIPT,24)
                save_project(project)
                return self.json_response({"project":project},201)
            if path=="/api/project/update":
                data=self.input_json()
                project=load_project(str(data.get("id","")))
                incoming=data.get("scenes")
                if not isinstance(incoming,list) or not 1<=len(incoming)<=500:
                    raise ValueError("La lista de escenas no es válida")
                scenes=[]
                old_by_id={s["id"]:s for s in project["scenes"]}
                for i,scene in enumerate(incoming):
                    visual=scene.get("visual","explain")
                    duration=float(scene.get("duration",0))
                    if visual not in VISUALS or not .2<=duration<=600:
                        raise ValueError(f"Revisa la escena {i+1}: duración o ilustración inválidas")
                    layout=scene.get("layout", "full" if scene.get("image_file") else "classic")
                    motion=scene.get("motion", "zoom_in")
                    if layout not in ("classic","full") or motion not in ("none","zoom_in","zoom_out","pan_left","pan_right"):
                        raise ValueError(f"Revisa la escena {i+1}: estilo o movimiento inválido")
                    scene_id=str(scene.get("id",uuid.uuid4().hex[:10]))[:16]
                    old=old_by_id.get(scene_id,{})
                    updated={"id":scene_id,"title":str(scene.get("title",""))[:90],
                                   "text":str(scene.get("text",""))[:1300],"duration":round(duration,3),"visual":visual,
                                   "layout":layout,"motion":motion,
                                   "speaker":scene.get("speaker") if scene.get("speaker") in ("personaje","silencio") else "narrador"}
                    if updated['text']==old.get('text') and updated['speaker']==old.get('speaker'):
                        for key in ('prompt','prompt_source'):
                            if key in old: updated[key]=old[key]
                    if old.get("image_file"):
                        updated["image_file"]=old["image_file"]
                    for key in ("video_file", "video_duration"):
                        if key in old: updated[key]=old[key]
                    scenes.append(updated)
                project["scenes"]=scenes
                project["target_duration"]=round(total_duration(project),2)
                save_project(project)
                return self.json_response(project)
            if path=="/api/project/delete":
                data=self.input_json()
                project_id=str(data.get("id",""))
                JOBS.delete_project(project_id)
                return self.json_response({"ok":True,"deleted_project_id":project_id,"exports_preserved":True})
            if path=="/api/audio/upload":
                project=load_project(self.param("id"))
                filename=self.headers.get("X-File-Name","narracion.mp3").lower()
                extension=Path(filename).suffix
                if extension not in (".mp3",".wav",".m4a",".ogg",".flac"):
                    raise ValueError("Audio permitido: MP3, WAV, M4A, OGG o FLAC")
                length=int(self.headers.get("Content-Length","0"))
                if not 0<length<=MAX_AUDIO:
                    raise ValueError("El audio debe pesar menos de 180 MB")
                audio_path=AUDIO/f"{project['id']}{extension}"
                with audio_path.open("wb") as handle:
                    remaining=length
                    while remaining:
                        data=self.rfile.read(min(1024*1024,remaining))
                        if not data:
                            raise ValueError("Transferencia de audio incompleta")
                        handle.write(data)
                        remaining-=len(data)
                length_seconds=audio_duration(audio_path)
                if length_seconds>3600:
                    raise ValueError("El audio debe durar como máximo una hora")
                old_duration=max(.1,total_duration(project))
                for scene in project["scenes"]:
                    scene["duration"]=round(scene["duration"]*length_seconds/old_duration,3)
                project["scenes"][-1]["duration"]=round(project["scenes"][-1]["duration"]+length_seconds-total_duration(project),3)
                project["audio_file"]=extension
                project["target_duration"]=round(length_seconds,2)
                project.pop("timing_source",None)
                analysis={"cuts_at_pauses":0,"intentional_pauses":0}
                try:
                    analysis=align_scenes_to_pauses(project,detect_pauses(audio_path),length_seconds)
                except (ValueError,OSError,subprocess.SubprocessError):
                    project["timing_source"]="estimado"
                save_project(project)
                return self.json_response({"ok":True,"duration":round(length_seconds,2),"project":project,"sync":analysis})
            if path=="/api/audio/fit":
                data=self.input_json()
                project=load_project(str(data.get("id","")))
                if not project.get("audio_file"):
                    raise ValueError("Importa primero el audio del documental")
                actual=audio_duration(AUDIO/f"{project['id']}{project['audio_file']}")
                old=total_duration(project)
                if old<=0:
                    raise ValueError("No se pueden ajustar escenas sin duración")
                for scene in project["scenes"]:
                    scene["duration"]=round(scene["duration"]*actual/old,3)
                project["scenes"][-1]["duration"]=round(project["scenes"][-1]["duration"]+actual-total_duration(project),3)
                project["target_duration"]=round(actual,2)
                project["timing_source"]="estimado"
                save_project(project)
                return self.json_response({"ok":True,"project":project})
            if path=="/api/audio/sync":
                data=self.input_json()
                project=load_project(str(data.get("id","")))
                if not project.get("audio_file"):
                    raise ValueError("Importa primero el audio del documental")
                filepath=AUDIO/f"{project['id']}{project['audio_file']}"
                duration=audio_duration(filepath)
                result=align_scenes_to_pauses(project,detect_pauses(filepath),duration)
                save_project(project)
                return self.json_response({"ok":True,"project":project,"sync":result})
            if path=="/api/srt/upload":
                project=load_project(self.param("id"))
                length=int(self.headers.get("Content-Length","0"))
                if not 0<length<=MAX_SRT:
                    raise ValueError("El archivo SRT debe pesar menos de 3 MB")
                try:
                    content=self.rfile.read(length).decode("utf-8-sig")
                except UnicodeError:
                    raise ValueError("Guarda el archivo SRT en UTF-8 y vuelve a intentarlo")
                target=(audio_duration(AUDIO/f"{project['id']}{project['audio_file']}")
                        if project.get("audio_file") else None)
                details=retime_existing_scenes(project,content,target_seconds=target)
                project["target_duration"]=round(total_duration(project),2)
                project["timing_source"]="srt"
                save_project(project)
                return self.json_response({"ok":True,"scenes":len(project["scenes"]),"project":project,"match":details})
            if path=="/api/scene/video/upload":
                project=load_project(self.param("id"))
                scene=next((s for s in project["scenes"] if s["id"]==self.param("scene")),None)
                if scene is None: raise ValueError("Escena no encontrada")
                length=int(self.headers.get("Content-Length","0"))
                if not 0<length<=200*1024*1024: raise ValueError("MP4 máximo 200 MB")
                directory=DATA/"videos"/project["id"]
                directory.mkdir(parents=True,exist_ok=True)
                name=uuid.uuid4().hex+".mp4"
                source=directory/(name+".upload"); target=directory/name
                try:
                    with source.open("wb") as out:
                        remaining=length
                        while remaining:
                            chunk=self.rfile.read(min(remaining,1024*1024))
                            if not chunk: raise ValueError("Transferencia incompleta")
                            out.write(chunk); remaining-=len(chunk)
                    duration=normalize(source,target)
                    scene.update(video_file=name,video_duration=duration)
                    save_project(project)
                except Exception:
                    target.unlink(missing_ok=True)
                    raise
                finally:
                    source.unlink(missing_ok=True)
                return self.json_response({"ok":True,"project":project})
            if path=="/api/scene/video/remove":
                data=self.input_json(); project=load_project(str(data.get("id","")))
                scene=next((s for s in project["scenes"] if s["id"]==data.get("scene")),None)
                if scene is None: raise ValueError("Escena no encontrada")
                scene.pop("video_file",None); scene.pop("video_duration",None)
                save_project(project)
                return self.json_response({"ok":True,"project":project})
            if path=="/api/scene/image/upload":
                project=load_project(self.param("id"))
                scene_id=self.param("scene")
                scene=next((item for item in project["scenes"] if item["id"]==scene_id),None)
                if scene is None:
                    raise ValueError("No se encontró la escena solicitada")
                length=int(self.headers.get("Content-Length","0"))
                if not 0<length<=MAX_IMAGE:
                    raise ValueError("La imagen debe pesar menos de 20 MB")
                raw=self.rfile.read(length)
                if len(raw)!=length:
                    raise ValueError("La imagen no se transfirió por completo")
                try:
                    with Image.open(io.BytesIO(raw)) as original:
                        if original.format not in ("JPEG","PNG","WEBP"):
                            raise ValueError("Usa una imagen JPG, PNG o WebP")
                        if original.width*original.height>40_000_000:
                            raise ValueError("La imagen es demasiado grande (máximo 40 megapíxeles)")
                        oriented=ImageOps.exif_transpose(original)
                        if "A" in oriented.getbands():
                            rgba=oriented.convert("RGBA")
                            photo=Image.new("RGB",rgba.size,"#f9fbfc")
                            photo.paste(rgba,mask=rgba.getchannel("A"))
                        else:
                            photo=oriented.convert("RGB")
                        photo.thumbnail((2048,2048),Image.Resampling.LANCZOS)
                except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
                    raise ValueError("No se pudo abrir la imagen. Prueba con JPG o PNG")
                directory=IMAGES/project["id"]
                directory.mkdir(parents=True,exist_ok=True)
                filename=uuid.uuid4().hex+".jpg"
                photo.save(directory/filename,"JPEG",quality=88,optimize=True)
                scene["image_file"]=filename
                scene["layout"]="full"
                scene.setdefault("motion","zoom_in")
                save_project(project)
                return self.json_response({"ok":True,"project":project})
            if path=="/api/scene/image/remove":
                data=self.input_json()
                project=load_project(str(data.get("id","")))
                scene=next((item for item in project["scenes"] if item["id"]==data.get("scene")),None)
                if scene is None:
                    raise ValueError("No se encontró la escena solicitada")
                scene.pop("image_file",None)
                scene["layout"]="classic"
                save_project(project)
                return self.json_response({"ok":True,"project":project,"file_preserved":True})
            if path=="/api/render":
                data=self.input_json()
                job=JOBS.submit(str(data.get("id","")),str(data.get("resolution","1280x720")),int(data.get("fps",24)))
                return self.json_response(job,201)
            if path=="/api/jobs/cancel":
                JOBS.cancel(str(self.input_json().get("id","")))
                return self.json_response({"ok":True})
            if path=="/api/jobs/clear_history":
                self.input_json()
                removed=JOBS.clear_history()
                return self.json_response({"ok":True,"removed":removed,"exports_preserved":True})
            return self.json_response({"error":"Ruta no encontrada"},404)
        except (ValueError,KeyError,TypeError,json.JSONDecodeError,FileNotFoundError) as exc:
            return self.json_response({"error":str(exc)},400)
        except Exception as exc:
            return self.json_response({"error":f"Error interno: {exc}"},500)


def main():
    parser=argparse.ArgumentParser(description="D1-Psystem · editor local de documentales")
    parser.add_argument("--port",type=int,default=8787)
    parser.add_argument("--no-browser",action="store_true")
    args=parser.parse_args()
    ensure_directories()
    if not UI.exists():
        raise RuntimeError(f"Interfaz no encontrada: {UI}")
    try:
        server=ThreadingHTTPServer(("127.0.0.1",args.port),Handler)
    except OSError as exc:
        raise SystemExit(
            f"No se pudo iniciar D1-Psystem en el puerto {args.port}. "
            "Puede que otra versión siga abierta. Cierra su ventana de PowerShell "
            "y vuelve a ejecutar start_windows.bat. "
            f"Detalle: {exc}"
        )
    url=f"http://127.0.0.1:{args.port}"
    print(f"\nD1-Psystem listo: {url}\nCtrl+C para cerrar.\n")
    if not args.no_browser:
        threading.Timer(1.1,lambda:webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nCerrando D1-Psystem…")
    finally:
        server.server_close()


if __name__=="__main__":
    main()
