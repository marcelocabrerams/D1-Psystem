"""Isolated export worker; stdout is a line-delimited progress protocol."""
import json, sys
from pathlib import Path
from .renderer import render_video
from .storyboard import scene_at

def emit(**data):
    print(json.dumps(data, ensure_ascii=True), flush=True)

def main():
    config=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    project=config.pop('project')
    def progress(n,total,elapsed):
        _,_,index=scene_at(project,(n-1)/config['fps'])
        emit(progress=round(n*100/total,1),eta_seconds=round((total-n)*elapsed/max(n,1)),scene=index+1)
    try:
        emit(report=render_video(project,progress=progress,**config))
    except Exception as exc:
        emit(error=str(exc))
        raise
if __name__=='__main__': main()
