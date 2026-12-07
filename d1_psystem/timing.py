"""Approximate scene timing from existing narration pauses, without cloud services.

This is not speech recognition or word-level forced alignment. It is useful for
detecting breaths and intentional silent passages, and remains user-editable.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .storyboard import total_duration


SILENCE_START = re.compile(r"silence_start:\s*([\d.]+)")
SILENCE_END = re.compile(r"silence_end:\s*([\d.]+)")


def detect_pauses(audio_path: str | Path) -> list[tuple[float, float]]:
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-i", str(audio_path),
         "-af", "silencedetect=noise=-38dB:d=0.30", "-f", "null", "-"],
        capture_output=True, text=True, timeout=120, check=False,
    )
    if proc.returncode != 0:
        raise ValueError("FFmpeg no pudo detectar las pausas del audio.")
    pauses = []
    start = None
    for line in proc.stderr.splitlines():
        found = SILENCE_START.search(line)
        if found:
            start = float(found.group(1))
        found = SILENCE_END.search(line)
        if found and start is not None:
            end = float(found.group(1))
            if end - start >= .30:
                pauses.append((start, end))
            start = None
    return pauses


def align_scenes_to_pauses(project: dict, pauses: list[tuple[float, float]], audio_seconds: float) -> dict:
    """Snap nearby scene cuts to breaths; anchor long explicit silences.

    All scene IDs, images and the exact order are preserved.
    """
    scenes = project.get("scenes") or []
    if not scenes:
        raise ValueError("No hay escenas que sincronizar.")
    if audio_seconds <= 0:
        raise ValueError("La duración del audio no es válida.")
    current_total = total_duration(project)
    if current_total <= 0:
        raise ValueError("Las escenas deben tener duraciones positivas.")
    original = [0.0]
    for scene in scenes:
        original.append(original[-1] + float(scene["duration"]) * audio_seconds / current_total)
    anchors = {0: 0.0, len(scenes): audio_seconds}
    used = set()
    anchored_silences = 0
    # Explicit no-voice blocks (e.g. a 6-second question pause) are strong anchors.
    for i, scene in enumerate(scenes):
        if scene.get("speaker") != "silencio" or float(scene["duration"]) < 1.5:
            continue
        desired_duration = float(scene["duration"])
        candidates = [(j, a, b) for j, (a, b) in enumerate(pauses)
                      if j not in used and b - a >= min(1.5, desired_duration * .6)]
        if not candidates:
            continue
        j, a, b = min(candidates,
                      key=lambda x: abs(x[1] - original[i]) + abs((x[2] - x[1]) - desired_duration) * 2)
        # Avoid anchoring an unrelated gap far from the expected location.
        if abs(a - original[i]) > max(25, audio_seconds * .12):
            continue
        if a <= anchors[0] or b >= anchors[len(scenes)]:
            continue
        anchors[i] = a
        anchors[i + 1] = b
        anchored_silences += 1
        used.add(j)
    # Piecewise warp around explicit silence anchors, then gently snap other cuts.
    positions = [0.0] * (len(scenes) + 1)
    keys = sorted(anchors)
    for left, right in zip(keys, keys[1:]):
        start, end = anchors[left], anchors[right]
        denominator = max(.0001, original[right] - original[left])
        for k in range(left, right + 1):
            positions[k] = start + (original[k] - original[left]) / denominator * (end - start)
    snapped = 0
    for i in range(1, len(scenes)):
        if i in anchors:
            continue
        goal = positions[i]
        min_limit = positions[i-1] + .25
        max_limit = positions[i+1] - .25
        if min_limit >= max_limit:
            continue
        window = min(2.4, max(.65, min(positions[i]-positions[i-1], positions[i+1]-positions[i])*.55))
        options = [(abs((a+b)/2-goal), (a+b)/2) for a, b in pauses
                   if .30 <= b-a <= 1.6 and min_limit < (a+b)/2 < max_limit
                   and abs((a+b)/2 - goal) <= window]
        if options:
            _, midpoint = min(options)
            positions[i] = midpoint
            snapped += 1
    new_durations = [positions[i+1]-positions[i] for i in range(len(scenes))]
    if any(duration < .2 for duration in new_durations):
        raise ValueError("Las pausas detectadas producirían una escena demasiado corta. Usa SRT o corrige los tiempos manualmente.")
    for scene, duration in zip(scenes,new_durations):
        scene["duration"] = round(duration, 3)
    scenes[-1]["duration"] = round(scenes[-1]["duration"] + audio_seconds-total_duration(project), 3)
    project["target_duration"] = round(audio_seconds, 2)
    project["timing_source"] = "pausas"
    return {"cuts_at_pauses": snapped, "intentional_pauses": anchored_silences}
