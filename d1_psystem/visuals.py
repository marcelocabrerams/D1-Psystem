"""Meteorology diagrams and fullscreen illustrated scenes rendered with Pillow.

Coordinate system is 1280x720, scaled to the requested output. No stock art,
external image calls or third-party illustrations are embedded.
"""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .storyboard import scene_at, total_duration


NAVY = "#142b47"
INK = "#243950"
BLUE = "#3c84bd"
LIGHT = "#c6e5f5"
CYAN = "#7cc7e9"
ORANGE = "#f36b3a"
PAPER = "#f9fbfc"
FAINT = "#e8eff3"
WHITE = "#ffffff"
IMAGES_DIR = Path(__file__).resolve().parent.parent / "user_data" / "images"


@lru_cache(maxsize=18)
def _image_panel(path: str, modified_ns: int, width: int, height: int) -> Image.Image:
    """Decode uploaded imagery once per size/change, preserving its aspect ratio."""
    with Image.open(path) as source:
        photo = ImageOps.exif_transpose(source).convert("RGB")
        photo.thumbnail((width, height), Image.Resampling.LANCZOS)
        panel = Image.new("RGB", (width, height), "#e8eff3")
        panel.paste(photo, ((width - photo.width) // 2, (height - photo.height) // 2))
        return panel


@lru_cache(maxsize=12)
def _fullscreen_base(path: str, modified_ns: int, width: int, height: int) -> Image.Image:
    """Cache a slightly oversized background for smooth camera movement."""
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
        return ImageOps.fit(image, (round(width * 1.18), round(height * 1.18)),
                            method=Image.Resampling.LANCZOS, centering=(.5,.5))


def _scene_image_path(project: dict, scene: dict) -> Path | None:
    name = scene.get("image_file")
    project_id = str(project.get("id", ""))
    if not isinstance(name, str) or not re_safe_filename(name) or not re_safe_project_id(project_id):
        return None
    path = IMAGES_DIR / project_id / name
    return path if path.is_file() else None


def _fullscreen_frame(project: dict, scene: dict, elapsed: float, width: int, height: int) -> Image.Image | None:
    path = _scene_image_path(project, scene)
    if path is None:
        return None
    base = _fullscreen_base(str(path), path.stat().st_mtime_ns, width, height)
    progress = ease(elapsed/max(.1, float(scene.get("duration",1))))
    motion = scene.get("motion", "zoom_in")
    if motion not in ("zoom_in", "zoom_out", "pan_left", "pan_right", "none"):
        motion = "zoom_in"
    zoom = (1.02 + progress*.11 if motion == "zoom_in" else
            1.13 - progress*.11 if motion == "zoom_out" else 1.06)
    crop_width = min(base.width, round(base.width/zoom))
    crop_height = min(base.height, round(base.height/zoom))
    travel_x = base.width - crop_width
    travel_y = base.height - crop_height
    offset = (progress if motion == "pan_right" else 1-progress if motion == "pan_left" else .5)
    left = round(travel_x*offset)
    top = round(travel_y*(.44+.12*progress if motion == "zoom_in" else .5))
    result = base.crop((left,top,left+crop_width,top+crop_height))
    return result.resize((width,height),Image.Resampling.BILINEAR)


def _custom_scene_image(p: "Painter", project: dict, scene: dict) -> bool:
    """Replace the scene's stock illustration with a locally stored image."""
    path = _scene_image_path(project, scene)
    if path is None:
        return False
    x1, y1 = p.xy(75, 140)
    x2, y2 = p.xy(771, 625)
    try:
        content = _image_panel(str(path), path.stat().st_mtime_ns, x2 - x1, y2 - y1)
        p.image.paste(content, (x1, y1))
        p.rounded((75, 140, 771, 625), 12, None, "#9ab8ca", 3)
        return True
    except (OSError, ValueError):
        return False


def re_safe_filename(name: str) -> bool:
    return len(name) == 36 and all(ch in "0123456789abcdef" for ch in name[:32]) and name[32:] == ".jpg"


def re_safe_project_id(value: str) -> bool:
    return len(value) == 12 and all(ch in "0123456789abcdef" for ch in value)

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
)
FONT_REGULAR = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
)


def font(size: int, bold: bool = False):
    for candidate in (FONT_CANDIDATES if bold else FONT_REGULAR):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, max(10, size))
    return ImageFont.load_default()


def ease(value: float) -> float:
    x = min(1.0, max(0.0, value))
    return x * x * (3 - 2 * x)


class Painter:
    def __init__(self, image: Image.Image):
        self.image = image
        self.d = ImageDraw.Draw(image)
        self.sx = image.width / 1280
        self.sy = image.height / 720
        self.sc = min(self.sx, self.sy)

    def box(self, coords):
        return tuple(round(v * (self.sx if i % 2 == 0 else self.sy)) for i, v in enumerate(coords))

    def xy(self, x, y):
        return round(x * self.sx), round(y * self.sy)

    def ellipse(self, coords, fill, outline=None, width=1):
        self.d.ellipse(self.box(coords), fill=fill, outline=outline, width=max(1, round(width * self.sc)))

    def rounded(self, coords, radius, fill, outline=None, width=1):
        self.d.rounded_rectangle(self.box(coords), radius=round(radius * self.sc), fill=fill,
                                 outline=outline, width=max(1, round(width * self.sc)))

    def line(self, points, fill=INK, width=3, joint="curve"):
        self.d.line([self.xy(x, y) for x, y in points], fill=fill,
                    width=max(1, round(width * self.sc)), joint=joint)

    def polygon(self, points, fill):
        self.d.polygon([self.xy(x, y) for x, y in points], fill=fill)

    def text(self, xy, value, size=24, fill=INK, bold=False, anchor=None):
        self.d.text(self.xy(*xy), value, font=font(round(size * self.sc), bold), fill=fill, anchor=anchor)


def paragraph(p: Painter, text: str, x: int, y: int, max_width: int, *, size=31, color=INK, max_lines=3):
    words = text.replace("\n", " ").split()
    lines = []
    current = ""
    face = font(round(size * p.sc))
    for word in words:
        candidate = f"{current} {word}".strip()
        if p.d.textbbox((0, 0), candidate, font=face)[2] <= max_width * p.sx or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    for i, line in enumerate(lines[:max_lines]):
        if i == max_lines - 1 and len(lines) > max_lines:
            line = line.rstrip(".,;:") + "…"
        p.text((x, y + i * (size + 16)), line, size=size, fill=color)


def cloud(p: Painter, x: float, y: float, scale=1.0, dark=False, drift=0):
    x += drift
    main = "#647e96" if dark else "#d8ecf6"
    shadow = "#45647c" if dark else "#b7d7e7"
    def e(dx, dy, w, h, fill):
        p.ellipse((x + dx * scale, y + dy * scale, x + (dx + w) * scale,
                   y + (dy + h) * scale), fill=fill, outline=INK, width=2)
    e(-110, -20, 112, 88, main)
    e(-55, -65, 118, 120, main)
    e(22, -85, 124, 135, main)
    e(90, -33, 104, 85, main)
    e(-111, 22, 304, 45, shadow)
    p.line([(x-92*scale, y+57*scale), (x+179*scale, y+57*scale)], shadow, 5)


def arrow(p: Painter, x, top, length, color=ORANGE, thickness=9, offset=0):
    y = top + offset
    p.line([(x, y + length), (x, y + 16)], color, thickness)
    p.polygon([(x-17, y+28), (x, y), (x+17, y+28)], color)


def hail(p: Painter, x, y, radius=70, layers=True, outline=True):
    p.ellipse((x-radius, y-radius, x+radius, y+radius), LIGHT, INK if outline else None, 4)
    if layers:
        for fact, col in ((.76, "#75b9df"), (.55, "#dbf1fb"), (.34, "#8ecae6"), (.15, "#e8f7fd")):
            r = radius * fact
            p.ellipse((x-r, y-r, x+r, y+r), col, "#64a9d1", 2)
    p.ellipse((x-radius*.56, y-radius*.66, x-radius*.2, y-radius*.3), WHITE)


def droplet(p: Painter, x, y, r=11, color=CYAN):
    p.ellipse((x-r, y-r/2, x+r, y+r*1.5), color, BLUE, 2)
    p.polygon([(x-r, y+2), (x, y-r*1.65), (x+r, y+2)], color)


def personaje(p: Painter, x, y, scale=1, wink=False):
    # A neutral presenter instead of the character used by the original project.
    p.rounded((x-58*scale,y+55*scale,x+58*scale,y+168*scale),18*scale,"#5579a8",INK,3)
    p.line([(x-58*scale,y+88*scale),(x-94*scale,y+139*scale)],INK,7)
    p.line([(x+58*scale,y+88*scale),(x+94*scale,y+139*scale)],INK,7)
    p.ellipse((x-56*scale,y-73*scale,x+56*scale,y+60*scale),"#e5b994",INK,4)
    p.polygon([(x-51*scale,y-23*scale),(x-53*scale,y-73*scale),
               (x+40*scale,y-78*scale),(x+54*scale,y-31*scale)],"#293d5a")
    p.ellipse((x-22*scale,y-7*scale,x-12*scale,y+5*scale),INK)
    if not wink:
        p.ellipse((x+12*scale,y-7*scale,x+22*scale,y+5*scale),INK)
    else:
        p.line([(x+11*scale,y+2*scale),(x+24*scale,y+2*scale)],INK,4)
    p.line([(x-12*scale,y+30*scale),(x,y+36*scale),(x+13*scale,y+30*scale)],INK,3)


def house(p: Painter, x, y, scale=1.0):
    p.rounded((x,y,x+180*scale,y+120*scale),4,"#edf0f2",INK,3)
    p.polygon([(x-18*scale,y),(x+90*scale,y-76*scale),(x+198*scale,y)],"#56718a")
    p.line([(x-18*scale,y),(x+90*scale,y-76*scale),(x+198*scale,y)],INK,3)
    p.rounded((x+40*scale,y+32*scale,x+92*scale,y+80*scale),3,LIGHT,INK,3)
    p.rounded((x+120*scale,y+35*scale,x+158*scale,y+120*scale),2,"#c99a6e",INK,3)


def sun(p: Painter, x, y, r=57):
    for n in range(12):
        angle=2*math.pi*n/12
        p.line([(x+math.cos(angle)*r*1.28,y+math.sin(angle)*r*1.28),
                (x+math.cos(angle)*r*1.7,y+math.sin(angle)*r*1.7)],"#f2b34e",7)
    p.ellipse((x-r,y-r,x+r,y+r),"#ffd26d","#e1a63c",3)


def uneven_hail(p: Painter, x, y, r=76, phase=0):
    points=[]
    for i in range(13):
        angle=2*math.pi*i/13+phase
        rad=r*(.85+.19*math.sin(i*3.1+phase))
        points.append((x+math.cos(angle)*rad,y+math.sin(angle)*rad))
    p.polygon(points,"#b0d9ee")
    p.line(points+[points[0]],INK,4)
    p.line([(x-r*.4,y-r*.2),(x-r*.12,y-r*.48),(x+r*.3,y-r*.32)],WHITE,6)


def art(p: Painter, visual: str, t: float, duration: float):
    progress = min(1.0, t/max(duration, .1))
    motion = math.sin(t*2.2)
    if visual in ("hail", "record"):
        cloud(p, 310, 185, 1.2, dark=True, drift=8*motion)
        radius = 35 + 95 * ease(progress * 1.6)
        hail(p, 400, 475, radius)
        if visual == "record":
            p.text((515, 270), "20,3 cm", 56, ORANGE, True)
            p.text((529, 348), "Vivian · 2010", 23, INK)
            p.line([(635,440),(635,560)], BLUE, 5)
            p.line([(625,440),(645,440)], BLUE, 5)
            p.line([(625,560),(645,560)], BLUE, 5)
        else:
            for n in range(5):
                droplet(p, 150+n*108, 350+(t*37+n*43)%115, 7)
    elif visual == "cloud":
        cloud(p, 350, 260, 1.55, dark=True, drift=7*motion)
        for n in range(6):
            x = 210+n*84
            droplet(p,x,480+(t*57+n*39)%95,8)
    elif visual == "updraft":
        cloud(p, 335, 160, 1.25, dark=True, drift=5*motion)
        for n in range(4):
            arrow(p,220+n*110,360,210,ORANGE if n%2 else BLUE,9,-(t*34+n*11)%40)
        hail(p,420,430-40*math.sin(t*1.6),39)
    elif visual == "droplets":
        cloud(p, 360, 190, 1.25, dark=False)
        hail(p, 410, 455, 45+20*ease(progress),True)
        for n in range(9):
            angle=n*2*math.pi/9 + t*.35
            distance=150-60*ease(progress)
            droplet(p,410+math.cos(angle)*distance,455+math.sin(angle)*distance,8)
    elif visual == "layers":
        max_layers = max(1,min(5,1+int(progress*5)))
        for n in range(max_layers,0,-1):
            r=35+n*27
            p.ellipse((420-r,430-r,420+r,430+r),"#d9f0fb" if n%2 else "#78b8dd",BLUE,3)
        p.text((280,602),"CAPAS DE HIELO",34,ORANGE,True)
    elif visual == "fall":
        cloud(p,320,145,1.3,dark=True)
        y=330+190*ease(progress)
        for n in range(5):
            p.line([(410+n*25,280+n*15),(410+n*25,380+n*15)],CYAN,3)
        hail(p,410,y,63)
        p.line([(105,620),(735,620)],"#8da98c",7)
    elif visual == "impact":
        house(p,310,490,1.25)
        cloud(p,320,180,1.2,dark=True)
        for n in range(8):
            y=300+(n*43+t*120)%230
            hail(p,180+n*55,y,8+n%3*2,False)
    elif visual == "temperature":
        p.rounded((300,260,375,550),34,"#e1f2f9",BLUE,4)
        p.ellipse((287,505,388,606),"#4e9dd2",BLUE,4)
        p.rounded((330,340,345,545),7,BLUE)
        p.text((425,322),"0°C",55,ORANGE,True)
        p.text((425,407),"AGUA LÍQUIDA",27,NAVY,True)
        p.text((425,455),"BAJO CERO",27,BLUE,True)
        for n in range(4):
            droplet(p,280+n*105,192+16*motion,12)
    elif visual == "personaje":
        personaje(p,405,395,1.45,wink=motion>.75)
        p.rounded((580,265,748,380),14,WHITE,BLUE,3)
        p.text((610,286),"¿POR QUÉ?",25,NAVY,True)
        p.text((617,328),"¡CIENCIA!",24,ORANGE,True)
    elif visual == "hand":
        p.rounded((120,410,276,527),37,"#f0bf9f",INK,4)
        for i, top in enumerate((352,316,310,339)):
            x=138+i*34
            p.rounded((x,top,x+31,453),16,"#f0bf9f",INK,3)
        p.ellipse((122,387,187,462),"#f0bf9f",INK,3)
        p.rounded((170,510,253,590),18,"#e7b594",INK,3)
        hail(p,520,415,110,True)
        p.line([(350,565),(690,565)],"#9bb4c1",5)
        p.text((137,610),"MANO",22,INK,True)
        p.text((472,610),"GRANIZO",22,ORANGE,True)
    elif visual == "summer":
        sun(p,240,235,76)
        cloud(p,515,273,.68,dark=False,drift=7*motion)
        hail(p,515,510,78)
        p.text((165,590),"VERANO",30,ORANGE,True)
        p.line([(310,456),(410,456)],BLUE,7)
        p.polygon([(403,442),(425,456),(403,470)],BLUE)
    elif visual == "supercell":
        cloud(p,363,215,1.55,dark=True,drift=5*motion)
        for n in range(3):
            p.ellipse((195+n*39,355+n*32,630-n*39,598-n*16),None,BLUE if n%2 else ORANGE,4)
        arrow(p,430,440,185,ORANGE,12,-(t*20)%28)
        p.text((270,610),"AIRE GIRATORIO",26,NAVY,True)
    elif visual == "cutaway":
        hail(p,405,425,146)
        p.line([(405,280),(405,572)],WHITE,6)
        for n in range(5):
            r=19+n*24
            p.ellipse((405-r,425-r,405+r,425+r),None,"#3c8fc7" if n%2 else WHITE,3)
        p.text((268,615),"ANILLOS INTERNOS",24,ORANGE,True)
    elif visual == "shapes":
        uneven_hail(p,205,426,73,t*.08)
        uneven_hail(p,415,414,99,t*.1)
        uneven_hail(p,632,440,68,t*.06)
        p.text((222,600),"FORMAS IRREGULARES",27,ORANGE,True)
    elif visual == "melting":
        sun(p,175,208,59)
        hail(p,425,415,107)
        for n in range(6):
            droplet(p,300+n*52,535+(t*28+n*17)%50,9)
        p.line([(165,610),(710,610)],"#9bb4c1",5)
        p.text((493,270),"AGUA",27,BLUE,True)
    elif visual == "seed":
        hail(p,360,408,29)
        for n in range(8):
            a=n*2*math.pi/8+t*.25
            droplet(p,360+math.cos(a)*180,408+math.sin(a)*170,11)
        p.ellipse((290,337,430,477),None,ORANGE,4)
        p.text((286,610),"NÚCLEO DE HIELO",29,NAVY,True)
    elif visual == "question":
        p.text((350,268),"¿?",176,ORANGE,True)
        hail(p,178,508,66)
        sun(p,650,495,39)
        p.text((259,598),"¿PUEDE CAER EN VERANO?",24,NAVY,True)
    elif visual == "safety":
        house(p,270,465,1.45)
        cloud(p,360,205,1.05,dark=True)
        for n in range(8):
            hail(p,155+n*80,320+(t*53+n*41)%80,10,False)
        p.text((262,625),"REFUGIO SEGURO",27,ORANGE,True)
    elif visual == "growth":
        for i,(x,r) in enumerate(((170,30),(380,63),(625,103))):
            hail(p,x,440,r)
            if i<2:
                p.line([(x+r+19,443),(x+r+62,443)],ORANGE,6)
                p.polygon([(x+r+54,432),(x+r+73,443),(x+r+54,455)],ORANGE)
        p.text((250,600),"CRECIMIENTO DEL GRANIZO",26,NAVY,True)
    else:
        cloud(p,320,285,1.1,dark=True,drift=10*motion)
        hail(p,365,535,75)
        arrow(p,560,345,190,ORANGE,10,-(t*19)%30)


def render_frame(project: dict, time_seconds: float, width=1280, height=720) -> Image.Image:
    if width < 320 or height < 180:
        raise ValueError("Resolución demasiado pequeña")
    scene, local_t, index = scene_at(project, time_seconds)
    if scene.get("layout", "full" if scene.get("image_file") else "classic") == "full":
        full = _fullscreen_frame(project,scene,local_t,int(width),int(height))
        if full is not None:
            return full
    img = Image.new("RGB", (int(width), int(height)), PAPER)
    p = Painter(img)
    scene_duration = max(.01,float(scene["duration"]))
    p.rounded((0,0,1280,14),0,NAVY)
    p.text((55,52),"D1",25,NAVY,True)
    p.text((153,52),"PSYSTEM",25,ORANGE,True)
    p.text((1032,57),"DOCUMENTAL 2D",15,"#667b8c",True)
    p.line([(54,101),(1226,101)],FAINT,3)
    p.rounded((800,155,1226,595),21,WHITE,"#d8e4ea",2)
    scene_title = str(scene.get("title") or "CIENCIA").upper()
    paragraph(p,scene_title,836,192,354,size=36,color=NAVY,max_lines=2)
    p.line([(838,315),(947,315)],ORANGE,7)
    paragraph(p,str(scene.get("text") or ""),836,358,350,size=24,color=INK,max_lines=5)
    if not _custom_scene_image(p, project, scene):
        art(p,scene.get("visual","explain"),local_t,scene_duration)
    # Production output is clean: no scene numbers, slide labels or progress bar.
    # Scene numbering remains in the editor where it is actually useful.
    return img
