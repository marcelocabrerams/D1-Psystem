"""Frame-accurate offline MP4 rendering, with an optional narrated soundtrack."""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import time
import tempfile
from pathlib import Path
from typing import Callable

from .storyboard import total_duration, scene_at
from .clips import ClipReader, clip_path
from .visuals import render_frame


def ffmpeg_available() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def audio_duration(path: str | Path) -> float:
    output = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        stderr=subprocess.STDOUT, text=True, timeout=20,
    ).strip()
    duration = float(output)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("No se pudo medir la duración del audio.")
    return duration


def render_video(
    project: dict,
    output: str | Path,
    *,
    width: int = 1280,
    height: int = 720,
    fps: int = 24,
    audio_path: str | Path | None = None,
    seconds: float | None = None,
    progress: Callable[[int, int, float], None] | None = None,
) -> dict:
    """Render in real time order. `seconds` truncates preview renders only."""
    if not ffmpeg_available():
        raise RuntimeError("Instala FFmpeg y añádelo al PATH antes de exportar.")
    if (width, height) not in ((640,360),(960,540),(1280,720),(1920,1080)):
        raise ValueError("Resolución no admitida.")
    if fps not in (12,24,30):
        raise ValueError("FPS no admitido.")
    duration = total_duration(project)
    if seconds is not None:
        duration = min(duration, max(.5, float(seconds)))
    count = math.ceil(duration * fps)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s:v", f"{width}x{height}",
        "-r", str(fps), "-i", "pipe:0",
    ]
    if audio_path:
        audio = Path(audio_path)
        if not audio.is_file():
            raise FileNotFoundError("No se encontró la narración de este proyecto.")
        command += ["-i", str(audio), "-map", "0:v:0", "-map", "1:a:0"]
    command += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p"]
    if audio_path:
        command += ["-c:a", "aac", "-b:a", "160k", "-af", "apad"]
    else:
        command += ["-an"]
    command += ["-t", f"{duration:.3f}", "-movflags", "+faststart", str(output)]
    started = time.monotonic()
    error_log = tempfile.TemporaryFile()
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=error_log)
    def read_error():
        error_log.seek(0)
        return error_log.read().decode("utf-8", "replace")
    reader=None
    active_index=None
    try:
        assert process.stdin is not None
        for n in range(count):
            scene, _, index = scene_at(project,n/fps)
            if index != active_index:
                if reader: reader.close(); reader=None
                path=clip_path(project,scene)
                if path: reader=ClipReader(path,width,height,fps)
                active_index=index
            process.stdin.write(reader.read() if reader else render_frame(project,n/fps,width,height).tobytes())
            if progress and (n%max(1,fps//2)==0 or n==count-1):
                progress(n+1,count,time.monotonic()-started)
        process.stdin.close()
        code = process.wait(timeout=120)
        error = read_error()
        if code:
            raise RuntimeError(f"FFmpeg no completó el video: {error[-700:]}")
    except (BrokenPipeError,OSError):
        if process.poll() is None: process.kill()
        process.wait(timeout=10)
        error = read_error()
        raise RuntimeError("Se interrumpió el renderizado: " + error[-700:])
    finally:
        try:
            if reader: reader.close()
        finally:
            if process.poll() is None:
                process.kill(); process.wait(timeout=10)
            if process.stdin and not process.stdin.closed:
                try: process.stdin.close()
                except OSError: pass
            error_log.close()
    elapsed = time.monotonic()-started
    if not output.is_file() or output.stat().st_size < 1000:
        raise RuntimeError("No se generó un archivo MP4 válido.")
    return {
        "output": str(output),
        "duration_seconds": round(duration,2),
        "render_seconds": round(elapsed,2),
        "frames": count,
        "frames_per_second_rendered": round(count/max(elapsed,.001),2),
        "width": width, "height": height, "fps": fps,
        "file_bytes": output.stat().st_size,
        "audio_included": bool(audio_path),
    }


def main():
    parser = argparse.ArgumentParser(description="Renderiza proyectos de D1-Psystem como MP4")
    parser.add_argument("project", help="Archivo .json de proyecto")
    parser.add_argument("--output", "-o", default="salida.mp4")
    parser.add_argument("--size", choices=["640x360","960x540","1280x720","1920x1080"], default="1280x720")
    parser.add_argument("--fps", type=int, choices=[12,24,30], default=24)
    parser.add_argument("--seconds", type=float, help="Limita la duración para pruebas")
    parser.add_argument("--audio", help="Audio MP3/WAV/M4A opcional")
    args = parser.parse_args()
    width,height = map(int,args.size.split("x"))
    project=json.loads(Path(args.project).read_text(encoding="utf-8"))
    def show(frame,total,elapsed):
        print(f"\rRenderizando: {frame*100/total:5.1f}% · {elapsed:.1f}s",end="",flush=True)
    report=render_video(project,args.output,width=width,height=height,fps=args.fps,seconds=args.seconds,audio_path=args.audio,progress=show)
    print("\n"+json.dumps(report,ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
