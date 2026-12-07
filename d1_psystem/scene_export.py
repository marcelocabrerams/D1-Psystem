"""Human-readable scene handoff for Flow and manual image production."""

from __future__ import annotations

from .storyboard import total_duration
from .smart_prompts import draft


VISUAL_BRIEFS = {
    "hail": "Large irregular hailstones falling during an intense summer thunderstorm, believable scale and material.",
    "cloud": "A towering cumulonimbus thundercloud with a clearly visible anvil, towering structure and realistic weather layers.",
    "updraft": "Educational cutaway inside a cumulonimbus showing warm moist air rising in a strong upward stream, carrying tiny ice particles.",
    "droplets": "Scientifically clear magnified view of supercooled liquid water droplets colliding with and freezing onto a small ice particle inside a storm.",
    "layers": "A cutaway of a hailstone with alternating translucent and white ice layers and small trapped air bubbles.",
    "fall": "A large hailstone dropping out of a storm cloud toward the ground, sense of gravity and motion, plausible size.",
    "record": "One unusually large irregular hailstone shown with an everyday scale reference, on a safe dry surface.",
    "impact": "Large hail striking roofs and parked vehicles during a thunderstorm, scientifically plausible damage, no people at risk.",
    "personaje": "A neutral illustrated presenter in an educational documentary scene, expressive and curious, no lettering.",
    "temperature": "Vertical cross section of the atmosphere, warm land below and freezing storm cloud levels above, visual temperature contrast without numeric labels.",
    "explain": "Clean cinematic educational illustration of the natural process described in the narration, showing the causal action instead of decorative clouds.",
    "hand": "Close-up of a human hand held beside an enormous irregular hailstone of roughly 20 cm diameter for a clear size comparison.",
    "summer": "A sunny warm Great Plains town transitioning into a hailstorm under a towering summer thundercloud.",
    "supercell": "Wide educational view of a rotating supercell thunderstorm with a structured updraft, imposing yet meteorologically plausible.",
    "cutaway": "Close-up cut section through a large hailstone revealing transparent and milky concentric ice growth layers.",
    "shapes": "Several real-looking hailstones with different irregular protrusions and lobed shapes on a plain background.",
    "melting": "A large hailstone falling through warm air, with droplets melting off its outer surface, science documentary style.",
    "seed": "Extreme macro view of a tiny ice embryo growing inside a storm cloud, water droplets nearby.",
    "question": "A striking frozen action shot of a hailstone suspended above a sunny landscape, evocative pause for a viewer question.",
    "safety": "A family safely sheltered indoors away from windows while heavy hail falls outside, responsible safety education.",
    "growth": "Sequential visual process within one frame showing an ice pellet gaining frozen water layers inside a thundercloud, no textual labels.",
}


def scene_prompt(scene: dict) -> str:
    spoken = (scene.get("text") or "").strip()
    visual = scene.get("visual") or "explain"
    hint = VISUAL_BRIEFS.get(visual, VISUAL_BRIEFS["explain"])
    lower = spoken.lower()
    if "vivian" in lower and ("23 de julio" in lower or "2010" in lower):
        hint = ("Opening establishing shot of the rural small town of Vivian in South Dakota "
                "during a powerful July summer thunderstorm; dark cumulonimbus, farms, houses, "
                "hailstones falling onto a rain-slick road. Artistic reconstruction, not an archival photo.")
    elif "vivian" in lower and ("veinte" in lower or "récord" in lower):
        hint = ("The documented giant hailstone from Vivian, South Dakota, around 20.3 cm across; "
                "close scale comparison with a ruler and ordinary objects, irregular realistic ice texture.")
    if scene.get("speaker") == "silencio":
        hint = "Quiet contemplative still composition of a giant hailstone beneath a summer storm cloud, a visual pause."
        spoken = "Intentional silent pause; NO spoken narration in this beat."
    return ("Create ONE polished 16:9 frame for an educational documentary. "
            "Hand-painted 2D animation illustration, expressive clean contours, "
            "cinematic lighting, elegant educational look (not photorealism, not 3D). "
            f"VISUAL ACTION: {hint} "
            f"MATCH THIS SPOKEN MOMENT EXACTLY (do not render these words): {spoken} "
            "No text or captions, no scene number, no slide label, no watermarks, no logos, "
            "no progress bar. Full-bleed landscape 16:9. Keep scientifically plausible proportions.")


def _clock(seconds: float) -> str:
    millis = max(0, round(seconds * 1000))
    return f"{millis//60000:02d}:{millis%60000//1000:02d}.{millis%1000:03d}"


def scene_plan_txt(project: dict) -> str:
    total = total_duration(project)
    timing = project.get("timing_source", "estimado")
    explain_timing = {
        "srt": "SRT: referencias de tiempo obtenidas de subtítulos con marcas reales.",
        "pausas": "PAUSAS: tiempos aproximados ajustados por silencios del audio; revisar con la voz.",
        "estimado": "ESTIMADO: distribución por palabras, no sincronización exacta con la voz.",
    }.get(timing, "ESTIMADO: revisar tiempos escuchando la narración.")
    lines = [
        "D1-PSYSTEM · PLAN DE ESCENAS PARA FLOW",
        "=" * 64,
        f"PROYECTO: {project['title']}",
        f"DURACIÓN: {_clock(total)} | ESCENAS: {len(project['scenes'])}",
        f"SINCRONIZACIÓN: {explain_timing}",
        f"AUDIO IMPORTADO: {'SÍ' if project.get('audio_file') else 'NO'}",
        "",
        "INSTRUCCIONES:",
        "1. Crea las imágenes manualmente en Flow usando el prompt de cada escena.",
        "2. Descarga y nombra cada imagen D1_001.png, D1_002.png, etc.",
        "3. En D1-Psystem utiliza 'Importar varias imágenes' para asignarlas.",
        "4. Comprueba la voz en el reproductor. Sin SRT, los tiempos son aproximados.",
        "5. Un personaje puede producirse aparte en Flow y montarse luego en un editor.",
        "",
    ]
    elapsed = 0.0
    for i, scene in enumerate(project["scenes"], 1):
        end = elapsed + float(scene["duration"])
        lines += [
            "-" * 64,
            f"ESCENA {i:03d} · {_clock(elapsed)} → {_clock(end)} · {float(scene['duration']):.2f} segundos",
            f"ARCHIVO ESPERADO: D1_{i:03d}.png",
            f"PERSONAJE: {scene.get('speaker', 'narrador').upper()}",
            f"IMAGEN EN SOFTWARE: {'ASIGNADA' if scene.get('image_file') else 'PENDIENTE'}",
            f"TÍTULO: {scene.get('title', '')}",
            f"ORIGEN DEL PROMPT: {scene.get('prompt_source', 'borrador local sin IA')}",
            "",
            "TEXTO EXACTO DE LA NARRACIÓN:" if scene.get("speaker") != "silencio" else "PAUSA SIN NARRACIÓN:",
            (scene.get("text") or "").strip() if scene.get("speaker") != "silencio" else "No hay voz en esta escena.",
            "",
            "PROMPT PARA FLOW (INGLÉS):",
            scene.get("prompt") or draft(project, i-1),
            "",
        ]
        elapsed = end
    return "\n".join(lines)
