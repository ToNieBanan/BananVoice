#!/usr/bin/env python3
"""Generuje ikonę BananVoice: mikrofon + banan + fale dźwięku.

Rysuje programowo w PIL (1024x1024) i zapisuje:
- bananvoice.png (1024x1024)
- bananvoice.ico (rozmiary 16, 24, 32, 48, 64, 128, 256)
"""
import math
import os

from PIL import Image, ImageDraw

S = 1024
HERE = os.path.dirname(os.path.abspath(__file__))


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def rounded_gradient(size, top, bottom, radius):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = img.load()
    for y in range(size):
        c = lerp(top, bottom, y / max(1, size - 1))
        for x in range(size):
            px[x, y] = c + (255,)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [6, 6, size - 7, size - 7], radius=radius, fill=255)
    img.putalpha(mask)
    return img


def banana_points(cx, cy, scale, angle_deg):
    pts = []
    for i in range(41):
        t = i / 40
        a = math.radians(-88 + 176 * t)
        r = 360 * scale
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    for i in range(40, -1, -1):
        t = i / 40
        a = math.radians(-88 + 176 * t)
        r = (360 - 215 * math.sin(math.pi * t) ** 0.65) * scale
        pts.append((cx + 55 * scale + r * math.cos(a), cy + r * math.sin(a)))
    a = math.radians(angle_deg)
    out = []
    for x, y in pts:
        dx, dy = x - cx, y - cy
        out.append((cx + dx * math.cos(a) - dy * math.sin(a),
                    cy + dx * math.sin(a) + dy * math.cos(a)))
    return out


def draw_banana(img, cx, cy, scale=1.0, angle=18):
    pts = banana_points(cx, cy, scale, angle)
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    shadow = [(x + 14, y + 18) for x, y in pts]
    draw.polygon(shadow, fill=(0, 0, 0, 90))
    top = pts[0]
    draw.line([(top[0] + 18 * scale, top[1] + 42 * scale),
               (top[0] + 58 * scale, top[1] - 62 * scale)],
              fill=(96, 140, 40, 255), width=max(8, int(36 * scale)))
    draw.ellipse([top[0] + 32 * scale, top[1] - 100 * scale,
                  top[0] + 88 * scale, top[1] - 48 * scale],
                 fill=(116, 168, 52, 255), outline=(70, 105, 28, 255),
                 width=max(4, int(8 * scale)))
    body = Image.new("RGBA", img.size, (0, 0, 0, 0))
    bd = ImageDraw.Draw(body)
    bd.polygon(pts, fill=(255, 204, 42, 255))

    def arc(radius, offset, a0, a1):
        out = []
        for i in range(31):
            t = i / 30
            a = math.radians(a0 + (a1 - a0) * t)
            r = radius(t) * scale
            x = cx + offset * scale + r * math.cos(a)
            y = cy + r * math.sin(a)
            aa = math.radians(angle)
            dx, dy = x - cx, y - cy
            out.append((cx + dx * math.cos(aa) - dy * math.sin(aa),
                        cy + dx * math.sin(aa) + dy * math.cos(aa)))
        return out

    edge = arc(lambda t: 360 - 190 * math.sin(math.pi * t) ** 0.65,
               48, -80, 80)
    bd.line(edge, fill=(232, 158, 24, 255),
            width=max(5, int(30 * scale)), joint="curve")
    stripe = arc(lambda t: 292, 30, -74, 74)
    bd.line(stripe, fill=(255, 244, 170, 255),
            width=max(5, int(22 * scale)), joint="curve")
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).polygon(pts, fill=255)
    body.putalpha(mask)
    layer.alpha_composite(body)
    draw.line(pts + [pts[0]], fill=(122, 72, 8, 255),
              width=max(6, int(14 * scale)), joint="curve")
    img.alpha_composite(layer)


def draw_microphone(img, cx, top):
    """Duży mikrofon studyjny: kapsuła z siatką, uchwyt U, nóżka i podstawa."""
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    # cień
    d.ellipse([cx - 190, top + 700, cx + 190, top + 770],
              fill=(0, 0, 0, 90))
    # uchwyt w kształcie U
    d.arc([cx - 215, top + 150, cx + 215, top + 610], start=0, end=180,
          fill=(200, 210, 235, 255), width=42)
    d.line([(cx - 215, top + 380), (cx - 215, top + 250)],
           fill=(200, 210, 235, 255), width=42)
    d.line([(cx + 215, top + 380), (cx + 215, top + 250)],
           fill=(200, 210, 235, 255), width=42)
    # nóżka i podstawa
    d.line([(cx, top + 590), (cx, top + 710)],
           fill=(200, 210, 235, 255), width=46)
    d.rounded_rectangle([cx - 175, top + 700, cx + 175, top + 752],
                        radius=26, fill=(160, 175, 215, 255),
                        outline=(40, 45, 80, 255), width=8)
    # kapsuła mikrofonu
    cap = [cx - 150, top, cx + 150, top + 470]
    d.rounded_rectangle(cap, radius=150, fill=(70, 80, 130, 255),
                        outline=(20, 22, 45, 255), width=14)
    # siatka kapsuły: poziome linie przycięte do kształtu
    grille = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(grille)
    for y in range(top + 36, top + 330, 42):
        gd.line([(cx - 150, y), (cx + 150, y)],
                fill=(170, 190, 235, 200), width=13)
    for x in range(cx - 100, cx + 101, 50):
        gd.line([(x, top), (x, top + 340)],
                fill=(120, 140, 200, 150), width=10)
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(cap, radius=150, fill=255)
    grille.putalpha(Image.composite(grille.getchannel("A"),
                                    Image.new("L", img.size, 0), mask))
    layer.alpha_composite(grille)
    d = ImageDraw.Draw(layer)
    # pasek i przycisk na kapsule
    d.rectangle([cx - 150, top + 345, cx + 150, top + 385],
                fill=(255, 205, 45, 255))
    d.ellipse([cx - 34, top + 398, cx + 34, top + 466],
              fill=(255, 90, 90, 255), outline=(120, 25, 25, 255), width=7)
    # połysk
    d.rounded_rectangle([cx - 118, top + 42, cx - 72, top + 300],
                        radius=23, fill=(255, 255, 255, 70))
    img.alpha_composite(layer)


def draw_sound_waves(draw, cx, cy):
    for r, w, alpha in ((120, 26, 255), (205, 22, 190), (290, 18, 120)):
        draw.arc([cx - r, cy - r, cx + r, cy + r], start=-58, end=58,
                 fill=(110, 220, 255, alpha), width=w)
        draw.arc([cx - r, cy - r, cx + r, cy + r], start=122, end=238,
                 fill=(110, 220, 255, alpha), width=w)


def make_icon():
    img = rounded_gradient(S, (43, 46, 92), (24, 24, 48), radius=190)
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for cx, cy, r, alpha in ((880, 120, 230, 42), (90, 930, 290, 34),
                             (920, 900, 160, 38)):
        od.ellipse([cx - r, cy - r, cx + r, cy + r],
                   fill=(120, 150, 255, alpha))
    overlay.putalpha(Image.composite(overlay.getchannel("A"),
                                     Image.new("L", img.size, 0),
                                     img.getchannel("A")))
    img.alpha_composite(overlay)
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle([10, 10, S - 11, S - 11], radius=186,
                        outline=(255, 205, 45, 160), width=10)

    # banan po prawej, lekko za mikrofonem
    draw_banana(img, cx=590, cy=560, scale=0.98, angle=22)
    # fale dźwięku wokół kapsuły
    d = ImageDraw.Draw(img, "RGBA")
    draw_sound_waves(d, 400, 330)
    # mikrofon po lewej
    draw_microphone(img, cx=400, top=105)
    # dymek rozmowy: widać, że ktoś mówi do mikrofonu
    d = ImageDraw.Draw(img, "RGBA")
    bubble = [58, 62, 372, 232]
    d.polygon([(300, 215), (392, 300), (215, 232)],
              fill=(255, 255, 255, 255), outline=(40, 45, 80, 255))
    d.rounded_rectangle(bubble, radius=62, fill=(255, 255, 255, 255),
                        outline=(40, 45, 80, 255), width=12)
    for i, cx in enumerate((138, 215, 292)):
        r = 27 + (10 if i == 1 else 0)
        d.ellipse([cx - r, 147 - r, cx + r, 147 + r],
                  fill=(58, 63, 122, 255))
    return img


def main():
    img = make_icon()
    png_path = os.path.join(HERE, "bananvoice.png")
    ico_path = os.path.join(HERE, "bananvoice.ico")
    img.save(png_path)
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64),
             (128, 128), (256, 256)]
    img.save(ico_path, format="ICO", sizes=sizes)
    print(f"Zapisano {png_path} ({img.size[0]}x{img.size[1]})")
    print(f"Zapisano {ico_path} (rozmiary: {', '.join(str(s[0]) for s in sizes)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
