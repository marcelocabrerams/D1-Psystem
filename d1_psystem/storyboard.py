"""Turn supplied narration into editable, time-estimated scene cards.

This is deliberately a deterministic storyboard assistant, not an LLM.  It
does not invent scientific facts or claim word-level alignment to the audio.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone


VISUALS = (
    "hail", "cloud", "updraft", "droplets", "layers", "fall",
    "record", "impact", "personaje", "temperature", "explain",
    "hand", "summer", "supercell", "cutaway", "shapes", "melting",
    "seed", "question", "safety", "growth",
)

VISUAL_NAMES = {
    "hail": "Granizo gigante",
    "cloud": "Nube de tormenta",
    "updraft": "Corrientes ascendentes",
    "droplets": "Gotas superenfriadas",
    "layers": "Capas de hielo",
    "fall": "Caída del granizo",
    "record": "Comparación de tamaño",
    "impact": "Impacto y seguridad",
    "personaje": "Personaje explica",
    "temperature": "Temperaturas",
    "explain": "Explicación científica",
    "hand": "Granizo junto a una mano",
    "summer": "Granizo en verano",
    "supercell": "Supercelda organizada",
    "cutaway": "Interior del granizo",
    "shapes": "Formas irregulares",
    "melting": "Hielo que se derrite",
    "seed": "Origen microscópico",
    "question": "Pregunta al espectador",
    "safety": "Refugio y seguridad",
    "growth": "Granizo en crecimiento",
}


def word_count(value: str) -> int:
    return len(re.findall(r"\b[\wÁÉÍÓÚÜÑáéíóúüñ-]+\b", value, re.UNICODE))


def infer_visual(value: str, speaker: str = "narrador") -> str:
    if speaker == "personaje":
        return "personaje"
    if speaker == "silencio":
        return "question"
    s = value.lower()
    if "vivian" in s and ("23 de julio" in s or "2010" in s):
        return "hail"
    rules = (
        ("hand", ("junto a una mano", "mano humana", "palma de una mano", "junto a la mano")),
        ("question", ("pregunta para ti", "piénsalo durante", "piensa tu respuesta")),
        ("safety", ("buscar refugio", "lejos de las ventanas", "puede ser peligroso", "edificio resistente")),
        ("record", ("vivian", "récord", "record", "veinte coma tres", "ochocientos ochenta")),
        ("supercell", ("supercelda", "giratoria", "organizada y giratoria")),
        ("cutaway", ("anillos", "cebolla", "burbuja de aire", "interior del granizo")),
        ("shapes", ("irregular", "salientes", "trozos de hielo unidos")),
        ("melting", ("derrite", "derretirse", "derretir", "fusión")),
        ("growth", ("gana volumen", "puede crecer", "seguir creciendo", "crecimiento de la piedra")),
        ("seed", ("partícula de hielo diminuta", "bolita de hielo", "tamaño de un guisante")),
        ("updraft", ("corrientes ascendentes", "corriente ascendente", "aire asciende", "aire sube", "ascendente", "suspendida")),
        ("droplets", ("superenfriadas", "gota", "líquida bajo cero")),
        ("layers", ("capas", "opacas", "transparentes")),
        ("impact", ("romper cristales", "dañar vehículos", "golpeando los tejados", "impacto")),
        ("fall", ("gravedad", "caída", "caer", "cae", "descender")),
        ("summer", ("verano", "hace calor", "tarde de verano")),
        ("temperature", ("grados", "temperatura", "bajo cero", "frío")),
        ("cloud", ("nube", "cumulonimbo", "tormenta")),
        ("hail", ("granizo", "hielo", "piedra")),
    )
    for key, words in rules:
        if any(w in s for w in words):
            return key
    return "explain"


def _split_beats(paragraph: str, target_words: int = 18, max_words: int = 24) -> list[str]:
    """Short semantic beats, favoring sentence and clause boundaries."""
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÑ¿¡])", paragraph)
    pieces = []
    for sentence in sentences:
        for clause in (re.split(r"(?<=[,;:])\s+", sentence) if word_count(sentence) > max_words else [sentence]):
            words=clause.split()
            if len(words) <= max_words:
                pieces.append(clause.strip())
            else:
                for i in range(0, len(words), target_words):
                    pieces.append(" ".join(words[i:i+target_words]))
    result = []
    current = ""
    for piece in pieces:
        if not piece:
            continue
        if current and word_count(current)+word_count(piece)>max_words:
            result.append(current)
            current=piece
        else:
            current=(current+" "+piece).strip()
        if word_count(current)>=target_words:
            result.append(current)
            current=""
    if current:
        if result and word_count(current)<6 and word_count(result[-1])+word_count(current)<=max_words:
            result[-1]+=" "+current
        else:
            result.append(current)
    return result


def split_cues(script: str) -> list[tuple[str, str]]:
    script = script.replace("\r\n", "\n").strip()
    if not script:
        return []
    speaker = "narrador"
    cues = []
    for block in re.split(r"\n\s*\n", script):
        block = block.strip()
        if not block:
            continue
        speaker_match = re.match(r"^(?:\*\*)?(NARRADOR|personaje)(?:\*\*)?\s*:?\s*(.*)$", block, re.I | re.S)
        if speaker_match:
            speaker = "personaje" if speaker_match.group(1).lower() == "personaje" else "narrador"
            block = speaker_match.group(2).strip()
        pause = re.search(r"\[\s*PAUSA[^\]]*(?:SEIS|6)\s*SEGUNDOS[^\]]*\]", block, flags=re.I)
        if pause:
            cues.append(("silencio", "6"))
        block = re.sub(r"\[[^\]]*(?:PAUSA|NO NARRAR|SILENCIO)[^\]]*\]", "", block, flags=re.I).strip()
        if not block:
            continue
        for beat in _split_beats(block):
            cues.append((speaker,beat))
    return cues


SCENE_COUNT_OPTIONS = (72, 90, 100, 120, 150)


def _set_scene_count(cues: list[tuple[str, str]], requested: int) -> list[tuple[str, str]]:
    """Adjust the scene count without dropping narration or mixing speakers.

    The automatic splitting remains untouched; this is only used when the
    creator explicitly chooses a count for a new documentary.
    """
    if requested not in SCENE_COUNT_OPTIONS:
        raise ValueError("Elige 72, 90, 100, 120 o 150 escenas, o usa Automático.")
    segments = list(cues)
    spoken_words = sum(word_count(text) for speaker, text in segments if speaker != "silencio")
    if spoken_words < requested * 5:
        raise ValueError(
            f"El guion tiene {spoken_words} palabras: es demasiado corto para {requested} "
            "escenas. Elige menos escenas o amplía la narración."
        )

    # Merge the shortest adjoining narration pieces first. Preserve character cues,
    # intentional silence and the original order of every spoken word.
    while len(segments) > requested:
        possible = [
            (word_count(segments[i][1]) + word_count(segments[i + 1][1]), i)
            for i in range(len(segments) - 1)
            if segments[i][0] == segments[i + 1][0] != "silencio"
        ]
        if not possible:
            raise ValueError("Hay demasiados cambios de narrador para esa cantidad de escenas.")
        _, i = min(possible)
        speaker, left = segments[i]
        segments[i:i + 2] = [(speaker, left + " " + segments[i + 1][1])]

    # Split the longest remaining narrated beat at a word boundary when a
    # concise script needs more scenes. Avoid fragments shorter than 5 words.
    while len(segments) < requested:
        possible = [
            (word_count(value), i) for i, (speaker, value) in enumerate(segments)
            if speaker != "silencio" and word_count(value) >= 10
        ]
        if not possible:
            raise ValueError("El guion no permite tantas escenas sin fragmentar demasiado la voz.")
        _, i = max(possible)
        speaker, value = segments[i]
        words = value.split()
        mid = len(words) // 2
        segments[i:i + 1] = [
            (speaker, " ".join(words[:mid])),
            (speaker, " ".join(words[mid:])),
        ]
    return segments


def make_project(title: str, script: str, duration_seconds: float, *, project_id: str | None = None,
                 scene_count: int | None = None) -> dict:
    title = title.strip()[:140]
    if not title:
        raise ValueError("Escribe un título para el video.")
    if not script.strip():
        raise ValueError("Pega una narración para crear escenas.")
    duration_seconds = float(duration_seconds)
    if not 10 <= duration_seconds <= 3600:
        raise ValueError("La duración debe estar entre 10 y 3600 segundos.")
    cues = split_cues(script)
    if not cues:
        raise ValueError("El guion no contiene narración válida.")
    if scene_count is not None:
        cues = _set_scene_count(cues, scene_count)
    silence_total=sum(float(text) for speaker,text in cues if speaker=="silencio")
    if duration_seconds-silence_total<4:
        raise ValueError("La pausa ocupa demasiado tiempo para la duración indicada.")
    weights = [max(word_count(s), 3) if speaker!="silencio" else 0 for speaker,s in cues]
    total = sum(weights)
    if not total:
        raise ValueError("El guion no contiene narración válida.")
    scenes = []
    assigned = 0.0
    for i, ((speaker, excerpt), weight) in enumerate(zip(cues, weights)):
        duration = (float(excerpt) if speaker=="silencio" else
                    round((duration_seconds-silence_total) * weight / total, 3))
        if i == len(cues) - 1:
            duration = round(duration_seconds - assigned, 3)
        assigned += duration
        visual = infer_visual(excerpt, speaker) if (re.search(r"\bgranizo\b", title.lower()) and not re.search(r"tornado|terremoto|sismo", title.lower())) or speaker != "narrador" else ("supercell" if re.search(r"\bsupercelda\b", excerpt.lower()) else "explain")
        scenes.append({
            "id": uuid.uuid4().hex[:10],
            "title": VISUAL_NAMES[visual],
            "text": "Piensa tu respuesta durante seis segundos." if speaker=="silencio" else excerpt,
            "duration": duration,
            "visual": visual,
            "speaker": speaker,
        })
    return {
        "id": project_id or uuid.uuid4().hex[:12],
        "title": title,
        "script": script,
        "target_duration": round(duration_seconds, 2),
        "audio_file": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "scenes": scenes,
        "version": 2,
    }


def total_duration(project: dict) -> float:
    return sum(max(float(s.get("duration", 0)), 0) for s in project.get("scenes", []))


def scene_at(project: dict, time_seconds: float) -> tuple[dict, float, int]:
    scenes = project["scenes"]
    if not scenes:
        raise ValueError("Este proyecto no tiene escenas.")
    elapsed = 0.0
    t = max(0, float(time_seconds))
    for i, scene in enumerate(scenes):
        duration = max(float(scene["duration"]), .01)
        if t < elapsed + duration or i == len(scenes) - 1:
            return scene, max(0, min(t - elapsed, duration)), i
        elapsed += duration
    return scenes[-1], 0, len(scenes) - 1
