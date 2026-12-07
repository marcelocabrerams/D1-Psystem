"""Local MP4 clips: silent, aspect-preserving cover, trim or hold last frame."""
import json, math, re, subprocess
from pathlib import Path
from PIL import Image
ROOT=Path(__file__).resolve().parent.parent

def clip_path(project,scene):
    name=scene.get('video_file'); pid=project.get('id','')
    if not name: return None
    if not re.fullmatch(r'[a-f0-9]{12}',pid) or not re.fullmatch(r'[a-f0-9]{32}\.mp4',name):
        raise ValueError('Identificador de video inválido')
    path=ROOT/'user_data'/'videos'/pid/name
    if not path.is_file(): raise FileNotFoundError('No se encontró el video de la escena')
    return path

def probe(path):
    data=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],timeout=30))
    stream=next((s for s in data['streams'] if s['codec_type']=='video' and not s.get('disposition',{}).get('attached_pic')),None)
    if not stream or 'mp4' not in data['format'].get('format_name','').split(','): raise ValueError('Se requiere un MP4 con pista de video')
    duration=float(stream.get('duration') or data['format']['duration'])
    if not math.isfinite(duration) or duration<=0: raise ValueError('Duración inválida')
    return duration

def normalize(source,target):
    probe(source)
    subprocess.run(['ffmpeg','-v','error','-y','-i',str(source),'-map','0:V:0','-an','-vf','scale=w=min(1920\\,iw):h=-2:force_original_aspect_ratio=decrease:force_divisible_by=2','-c:v','libx264','-preset','veryfast','-crf','20','-pix_fmt','yuv420p','-movflags','+faststart',str(target)],check=True,timeout=600,stderr=subprocess.PIPE)
    return probe(target)

def filters(w,h,fps):
    return f'scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps={fps},tpad=stop_mode=clone:stop_duration=1'

class ClipReader:
    def __init__(self,path,w,h,fps):
        self.size=w*h*3; self.last=None
        self.proc=subprocess.Popen(['ffmpeg','-v','error','-threads','1','-i',str(path),'-an','-vf',filters(w,h,fps),'-threads','1','-f','rawvideo','-pix_fmt','rgb24','pipe:1'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    def read(self):
        raw=self.proc.stdout.read(self.size)
        if len(raw)==self.size: self.last=raw
        if self.last is None: raise RuntimeError('No se pudo decodificar el MP4')
        return self.last
    def close(self):
        self.proc.stdout.close()
        if self.proc.poll() is None: self.proc.terminate()
        try: self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill(); self.proc.wait(timeout=5)

def preview(path,t,w,h,duration):
    t=max(0,min(t,max(0,duration-.15)))
    raw=subprocess.check_output(['ffmpeg','-v','error','-ss',str(t),'-i',str(path),'-an','-vf',f'scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1','-frames:v','1','-threads','1','-f','rawvideo','-pix_fmt','rgb24','pipe:1'],timeout=20)
    if len(raw)!=w*h*3: raise ValueError('No se pudo previsualizar el MP4')
    return Image.frombytes('RGB',(w,h),raw)
