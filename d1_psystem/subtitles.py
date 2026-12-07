"""Build timed visual beats from an SRT transcript of the actual narration.

SRT timestamps come from an external transcriber, not from word-count guesses.
This is optional: the ordinary storyboard still works without an SRT.
"""

from __future__ import annotations

import re
import uuid
import bisect
import difflib
import unicodedata

from .storyboard import VISUAL_NAMES, infer_visual


_TIMING = re.compile(
    r"(?P<start>\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})\s*-->\s*"
    r"(?P<end>\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})"
)


def _seconds(value: str) -> float:
    hours, minutes, seconds = value.replace(",", ".").split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def parse_srt(content: str) -> list[dict]:
    """Read standard SRT blocks; discard indices and caption formatting."""
    blocks = re.split(r"\n\s*\n", content.lstrip("\ufeff").replace("\r\n", "\n").strip())
    subtitles = []
    for block in blocks:
        lines = block.splitlines()
        timeline_index = next((i for i,line in enumerate(lines) if _TIMING.search(line)),None)
        if timeline_index is None:
            continue
        match = _TIMING.search(lines[timeline_index])
        assert match is not None
        start,end=_seconds(match.group("start")),_seconds(match.group("end"))
        caption=" ".join(re.sub(r"<[^>]*>","",line).strip() for line in lines[timeline_index+1:]).strip()
        caption=re.sub(r"\s+"," ",caption)
        if not caption or end<=start or start<0 or end>3600:
            continue
        subtitles.append({"start":start,"end":end,"text":caption})
    if not subtitles:
        raise ValueError("El archivo SRT no contiene subtítulos con tiempos válidos.")
    subtitles.sort(key=lambda c:c["start"])
    return subtitles


def scenes_from_srt(project: dict, content: str, *, target_seconds: float | None = None) -> list[dict]:
    """Group timestamped captions into roughly 5–8s scenes, preserving gaps."""
    cues=parse_srt(content)
    # Without an imported soundtrack, the SRT itself defines the video length.
    duration=float(target_seconds if target_seconds is not None else cues[-1]["end"])
    if duration<=0:
        raise ValueError("La duración del proyecto no es válida.")
    events=[]
    current=None

    def commit():
        nonlocal current
        if current is not None:
            events.append(current)
            current=None

    for cue in cues:
        if cue["start"] >= duration:
            break
        start=max(0.0,cue["start"])
        end=min(duration,cue["end"])
        if current is None:
            current={"start":start,"end":end,"text":cue["text"],"speaker":"narrador"}
            continue
        span=end-current["start"]
        word_count=len((current["text"]+" "+cue["text"]).split())
        if start-current["end"]>1.5 or span>8.5 or word_count>27:
            commit()
            current={"start":start,"end":end,"text":cue["text"],"speaker":"narrador"}
        else:
            current["end"]=max(current["end"],end)
            current["text"]+=" "+cue["text"]
    commit()
    if not events:
        raise ValueError("El SRT no contiene narración dentro de la duración del proyecto.")

    # Mark personaje when a caption contains a distinctive phrase from a personaje block.
    character_blocks=[re.sub(r"[^\wáéíóúüñ ]","",s["text"].lower())
                for s in project.get("scenes",[]) if s.get("speaker")=="personaje"]
    scenes=[]
    cursor=0.0
    def append_scene(speaker: str, text: str, visual: str, seconds: float):
        if seconds<.2:
            return
        scenes.append({
            "id":uuid.uuid4().hex[:10],"speaker":speaker,"text":text,
            "visual":visual,"title":VISUAL_NAMES[visual],"duration":round(seconds,3),
        })

    for event in events:
        start=max(cursor,event["start"])
        if start-cursor>.2:
            append_scene("silencio","Pausa de la narración.","question",start-cursor)
        end=max(start,event["end"])
        clean=re.sub(r"[^\wáéíóúüñ ]","",event["text"].lower())
        phrases=[" ".join(clean.split()[i:i+4]) for i in range(max(0,len(clean.split())-3))]
        speaker=("personaje" if character_blocks and any(phrase in b for b in character_blocks for phrase in phrases)
                 else "narrador")
        visual=infer_visual(event["text"],speaker)
        append_scene(speaker,event["text"],visual,end-start)
        cursor=end
    if duration-cursor>.2:
        append_scene("silencio","Pausa al final.","question",duration-cursor)
    if not scenes:
        raise ValueError("No se pudieron crear escenas a partir del SRT.")
    # Rounding can create a few milliseconds of drift; fix the final scene.
    scenes[-1]["duration"]=round(scenes[-1]["duration"]+duration-sum(s["duration"] for s in scenes),3)
    if len(scenes)>500:
        raise ValueError("El SRT contiene demasiadas escenas (máximo 500).")
    return scenes


def _words(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKD", text.casefold())
    normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return re.findall(r"[a-z0-9]+", normalized)


def retime_existing_scenes(project: dict, content: str, *, target_seconds: float | None = None) -> dict:
    """Keep edited scene cards, imported images, and the original exact script.

    Map script words to timed transcript words; never regenerate the storyboard.
    When the SRT is unrelated, fail safely instead of destroying scene edits.
    """
    cues = parse_srt(content)
    scenes = project.get("scenes") or []
    script_words = []
    end_positions = []
    for scene in scenes:
        if scene.get("speaker") != "silencio":
            script_words.extend(_words(scene.get("text", "")))
        end_positions.append(len(script_words))
    caption_words = []
    starts = []
    ends = []
    for cue in cues:
        words = _words(cue["text"])
        for i, word in enumerate(words):
            caption_words.append(word)
            starts.append(cue["start"] + (cue["end"] - cue["start"]) * i / len(words))
            ends.append(cue["start"] + (cue["end"] - cue["start"]) * (i + 1) / len(words))
    if not script_words or not caption_words:
        raise ValueError("El SRT y el guion deben contener palabras para sincronizar.")
    matcher = difflib.SequenceMatcher(None, script_words, caption_words, autojunk=False)
    if matcher.ratio() < .45:
        raise ValueError("El texto del SRT no coincide suficientemente con el guion. No se borró ninguna escena ni imagen.")
    anchors = [(0, 0), (len(script_words), len(caption_words))]
    for block in matcher.get_matching_blocks():
        if block.size:
            anchors.extend((block.a + k, block.b + k) for k in range(block.size + 1))
    anchors.sort()
    anchor_x = [a for a, _ in anchors]

    def word_index(position: int) -> float:
        i = bisect.bisect_right(anchor_x, position)
        left = anchors[max(0, i-1)]
        right = anchors[min(len(anchors)-1, i)]
        if left[0] == right[0]:
            return float(left[1])
        return left[1] + (position-left[0])*(right[1]-left[1])/(right[0]-left[0])

    def time_at(position: int) -> float:
        index = word_index(position)
        if index >= len(starts):
            return ends[-1]
        if index <= 0:
            return starts[0]
        lower = int(index)
        fraction = index - lower
        if lower + 1 >= len(starts):
            return starts[lower]
        return starts[lower] * (1-fraction) + starts[lower+1]*fraction

    duration = float(target_seconds if target_seconds is not None else cues[-1]["end"])
    boundaries = [0.0] + [time_at(idx) for idx in end_positions[:-1]] + [duration]
    # A silence has no transcript words: use the actual gap between SRT cues.
    gaps = [(a["end"], b["start"]) for a, b in zip(cues, cues[1:]) if b["start"]-a["end"]>=1.4]
    for i, scene in enumerate(scenes):
        if scene.get("speaker") != "silencio" or i == 0 or i == len(scenes)-1:
            continue
        expected = boundaries[i]
        need = float(scene.get("duration", 0))
        choices = [(abs(a-expected)+abs((b-a)-need)*2,a,b) for a,b in gaps if b-a >= max(1.4,need*.5)]
        if not choices:
            raise ValueError("El SRT no marca la pausa larga del guion. Corrige el SRT; las imágenes siguen guardadas.")
        _, a, b = min(choices)
        if abs(a-expected)>max(35,duration*.15):
            raise ValueError("La pausa del SRT está demasiado lejos de la pausa del guion.")
        boundaries[i], boundaries[i+1] = a, b
    if any(b-a<.2 for a,b in zip(boundaries,boundaries[1:])):
        raise ValueError("El SRT crea escenas demasiado cortas. Revisa que el texto y las pausas coincidan con el guion.")
    for scene, a, b in zip(scenes, boundaries, boundaries[1:]):
        scene["duration"] = round(b-a,3)
    scenes[-1]["duration"] = round(scenes[-1]["duration"] + duration - sum(s["duration"] for s in scenes),3)
    project["target_duration"] = round(duration,2)
    project["timing_source"] = "srt"
    return {"scenes_preserved":len(scenes), "matching_score":round(matcher.ratio(),3)}
