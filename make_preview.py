#!/usr/bin/env python3
"""Generuje wierny podgląd nowego GUI BananVoice do podglad-gui.png."""
from PIL import Image, ImageDraw, ImageFont

S = 2  # skala renderowania względem okna 640x920
DY = 150  # miejsce na baner BRAK KABLA, kreator i pasek pobierania
W, H = 640 * S, (1174 + DY + 36) * S
BG = "#0d1026"
CARD = "#1d2147"
EDGE = "#343a75"
BUTTON = "#2b3168"
ACCENT = "#ffd21f"
GREEN = "#2fe08a"
FG = "#ffffff"
MUTED = "#b9bdf0"
DARK_TEXT = "#07351d"

SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
SANS_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
EMOJI_FONT = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"


def font(size, bold=False):
    return ImageFont.truetype(SANS_BOLD if bold else SANS, int(size * S))


def xy(x, y):
    return int(x * S), int(y * S)


def box(x1, y1, x2, y2):
    return [int(x1 * S), int(y1 * S), int(x2 * S), int(y2 * S)]


def rounded(draw, coords, radius, **kwargs):
    draw.rounded_rectangle(box(*coords), radius=int(radius * S), **kwargs)


def emoji_image(char, size):
    canvas = Image.new("RGBA", (190, 190), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.text((10, 10), char, font=ImageFont.truetype(EMOJI_FONT, 109),
              embedded_color=True)
    bbox = canvas.getbbox()
    if bbox:
        canvas = canvas.crop(bbox)
    target_h = max(1, int(size * S))
    target_w = max(1, round(canvas.width * target_h / canvas.height))
    return canvas.resize((target_w, target_h), Image.LANCZOS)


def centered(draw, img, center_x, y, text, text_font, fill=FG, emoji=None,
             emoji_size=22, gap=7):
    text_w = draw.textlength(text, font=text_font)
    icon = emoji_image(emoji, emoji_size) if emoji else None
    total = text_w + ((icon.width + gap * S) if icon else 0)
    x = center_x * S - total / 2
    if icon:
        img.alpha_composite(icon, (int(x), int(y * S)))
        x += icon.width + gap * S
    draw.text((x, y * S), text, font=text_font, fill=fill)


def card(draw, y1, y2):
    rounded(draw, (20, y1, 620, y2), 18, fill=CARD, outline=EDGE, width=S)


def slider(draw, y, ratio, left_label, right_label):
    x1, x2 = 46, 594
    rounded(draw, (x1, y, x2, y + 12), 6, fill="#11163a")
    knob = x1 + ratio * (x2 - x1)
    rounded(draw, (x1, y, knob, y + 12), 6, fill=GREEN)
    draw.ellipse(box(knob - 13, y - 7, knob + 13, y + 19), fill="#ffffff",
                 outline=ACCENT, width=3 * S)
    draw.ellipse(box(knob - 4, y + 2, knob + 4, y + 10), fill=GREEN)
    draw.text(xy(x1, y + 18), left_label, font=font(9), fill=MUTED)
    w = draw.textlength(right_label, font=font(9))
    draw.text((x2 * S - w, (y + 18) * S), right_label, font=font(9),
              fill=MUTED)


def main():
    img = Image.new("RGBA", (W, H), BG)
    draw = ImageDraw.Draw(img)
    icon = Image.open("bananvoice.png").convert("RGBA")

    # Pasek tytułu Windows.
    draw.rectangle(box(0, 0, 640, 40), fill="#090b1d")
    img.alpha_composite(icon.resize((28 * S, 28 * S), Image.LANCZOS),
                        xy(10, 6))
    draw.text(xy(46, 11), "BananVoice — modulator głosu", font=font(11),
              fill=FG)
    draw.text(xy(548, 9), "—", font=font(14), fill=MUTED)
    draw.text(xy(582, 10), "□", font=font(13), fill=MUTED)
    draw.text(xy(614, 8), "×", font=font(16), fill=MUTED)

    # Gradientowy nagłówek jak w aplikacji.
    for i in range(640):
        ratio = i / 639
        r = int(0x13 + (0x35 - 0x13) * ratio)
        g = int(0x16 + (0x1d - 0x16) * ratio)
        b = int(0x45 + (0x6b - 0x45) * ratio)
        draw.line([(i * S, 40 * S), (i * S, 152 * S)],
                  fill=f"#{r:02x}{g:02x}{b:02x}", width=S)
    for radius, color in [(60, "#2a2f66"), (46, "#323778"),
                          (32, "#3d428c"), (18, "#4a4f9e")]:
        draw.ellipse(box(548 - radius, 96 - radius, 548 + radius,
                         96 + radius), outline=color, width=3 * S)
    rounded(draw, (22, 58, 98, 134), 20, fill="#0d1026", outline=ACCENT,
            width=2 * S)
    img.alpha_composite(icon.resize((68 * S, 68 * S), Image.LANCZOS),
                        xy(26, 62))
    draw.text(xy(116, 66), "BananVoice", font=font(29, True), fill=FG)
    draw.text(xy(118, 108), "Modulator głosu na żywo", font=font(13),
              fill=MUTED)
    mic = emoji_image("🎙️", 28)
    img.alpha_composite(mic, xy(534, 82))
    banana = emoji_image("🍌", 24)
    img.alpha_composite(banana, xy(350, 106))

    # Status i poziom głosu.
    card(draw, 166, 252)
    rounded(draw, (32, 176, 608, 218), 21, fill="#451b2c",
            outline="#8a3550", width=S)
    draw.ellipse(box(50, 190, 64, 204), fill="#ff5a6e")
    draw.text(xy(76, 186), "WYŁĄCZONY — Hacker; BRAK KABLA",
              font=font(12, True), fill=FG)
    rounded(draw, (32, 228, 608, 240), 6, fill="#11163a")
    rounded(draw, (32, 228, 190, 240), 6, fill=GREEN)

    # Kreator pierwszego uruchomienia: brak kabla + ZAINSTALUJ WSZYSTKO.
    rounded(draw, (20, 264, 620, 264 + DY - 14), 18, fill="#451b2c",
            outline="#ff5a6e", width=S)
    draw.text(xy(34, 276), "✕ BRAK KABLA — Discord usłyszy normalny głos!",
              font=font(13, True), fill="#ff8fa0")
    draw.text(xy(34, 304), "Kliknij ZAINSTALUJ WSZYSTKO: pobiorę oficjalny",
              font=font(10), fill="#e8eaff")
    draw.text(xy(34, 322), "VB-CABLE i uruchomię instalator jako administrator.",
              font=font(10), fill="#e8eaff")
    draw.text(xy(34, 340), "Potem restart, a kabel wykryję sam.",
              font=font(10), fill="#e8eaff")
    rounded(draw, (404, 278, 606, 330), 16, fill=ACCENT, outline=EDGE,
            width=S)
    centered(draw, img, 505, 294, "ZAINSTALUJ WSZYSTKO",
             font(11, True), fill="#3a2d00", emoji="🚀", emoji_size=20)
    # Pasek postępu pobierania z oficjalnej strony vb-audio.com.
    draw.text(xy(34, 362), "Pobieranie VB-CABLE: 65%", font=font(9, True),
              fill=FG)
    rounded(draw, (34, 380, 606, 394), 7, fill="#11163a")
    rounded(draw, (34, 380, 34 + int(572 * 0.65), 394), 7, fill=GREEN)

    # Urządzenia.
    card(draw, 264 + DY, 382 + DY)
    img.alpha_composite(emoji_image("🎙️", 20), xy(34, 280 + DY))
    img.alpha_composite(emoji_image("🔊", 20), xy(34, 324 + DY))
    draw.text(xy(58, 282 + DY), "Mikrofon", font=font(11, True), fill=FG)
    draw.text(xy(58, 326 + DY), "Wyjście Discord", font=font(11, True), fill=FG)
    for y, value in [(274 + DY, "Mikrofon (Realtek Audio)"),
                     (318 + DY, "Speakers / Headphones (Realtek)")]:
        rounded(draw, (184, y, 606, y + 34), 9, fill="#12163a",
                outline=EDGE, width=S)
        draw.text(xy(196, y + 8), value, font=font(11), fill=FG)
        draw.polygon([xy(582, y + 13), xy(594, y + 13), xy(588, y + 21)],
                     fill=ACCENT)
    draw.text(xy(184, 354 + DY),
              "START sam ustawi CABLE Input.",
              font=font(8), fill=MUTED)
    draw.text(xy(184, 368 + DY),
              "Głośniki tylko do TESTU.",
              font=font(8), fill=MUTED)
    rounded(draw, (430, 350 + DY, 606, 378 + DY), 12, fill=BUTTON,
            outline=EDGE, width=S)
    centered(draw, img, 518, 356 + DY, "↻  Odśwież urządzenia", font(9, True))

    # Głosy.
    draw.text(xy(20, 396 + DY), "Wybierz głos", font=font(15, True), fill=FG)
    draw.text(xy(20, 420 + DY), "Kliknij duży przycisk — zmiana jest płynna.",
              font=font(10), fill=MUTED)
    voices = [
        ("🕶️", "Hacker"), ("👶", "Dziecko"), ("🔊", "Bardzo niski"),
        ("🎈", "Wysoki"), ("🤖", "Robot"), ("😈", "Demon"),
        ("🐿️", "Wiewiórka"), ("📻", "Radio"), ("👽", "Kosmita"),
        ("🙂", "Normalny"),
    ]
    left, top, gap = 20, 444 + DY, 8
    btn_w = (600 - 2 * gap) / 3
    btn_h = 58
    for i, (emoji, label) in enumerate(voices):
        x = left + (i % 3) * (btn_w + gap)
        y = top + (i // 3) * (btn_h + gap)
        selected = i == 0
        rounded(draw, (x, y, x + btn_w, y + btn_h), 18,
                fill=GREEN if selected else BUTTON,
                outline=ACCENT if selected else EDGE,
                width=(3 if selected else 1) * S)
        centered(draw, img, x + btn_w / 2, y + 16, label, font(13, True),
                 fill=DARK_TEXT if selected else FG, emoji=emoji,
                 emoji_size=24, gap=6)

    # Suwaki.
    card(draw, 714 + DY, 858 + DY)
    draw.text(xy(62, 728 + DY), "Wysokość głosu: +0 półtonów",
              font=font(11, True), fill=FG)
    img.alpha_composite(emoji_image("🎚️", 20), xy(36, 726 + DY))
    slider(draw, 756 + DY, 0.5, "niżej  −12", "+12  wyżej")
    draw.text(xy(62, 790 + DY), "Echo: 35%", font=font(11, True), fill=FG)
    img.alpha_composite(emoji_image("🔁", 20), xy(36, 788 + DY))
    slider(draw, 818 + DY, 0.41, "bez echa", "dużo echa")
    # START i nagrywanie.
    rounded(draw, (20, 870 + DY, 314, 936 + DY), 20, fill=GREEN, outline=ACCENT,
            width=2 * S)
    centered(draw, img, 167, 888 + DY, "▶   START", font(18, True),
             fill=DARK_TEXT)
    rounded(draw, (326, 870 + DY, 620, 936 + DY), 20, fill=BUTTON, outline=EDGE,
             width=S)
    centered(draw, img, 473, 891 + DY, "●  Nagrywaj WAV", font(12, True))

    # TEST GŁOSU.
    rounded(draw, (20, 948 + DY, 620, 1006 + DY), 20, fill=ACCENT, outline=EDGE,
            width=S)
    centered(draw, img, 320, 965 + DY, "TESTUJ GŁOS — mów, a usłyszysz siebie",
             font(13, True), fill="#3a2d00", emoji="🎧", emoji_size=24)

    # Instrukcja VB-CABLE.
    card(draw, 1026 + DY, 1194 + DY)
    img.alpha_composite(emoji_image("🎧", 20), xy(34, 1038 + DY))
    draw.text(xy(60, 1040 + DY), "Discord i gry — VB-CABLE",
              font=font(11, True), fill=ACCENT)
    info = [
        "1. Kliknij ZAINSTALUJ WSZYSTKO — pobiorę oficjalny VB-CABLE.",
        "2. W instalatorze kliknij Install Driver, potem restart komputera.",
        "3. Po restarcie sam wykryję kabel i ustawię CABLE Input.",
        "4. Discord: Głos i wideo → Mikrofon = CABLE Output.",
        "5. Wyłącz Krisp i anulowanie echa, jeśli efekt jest słaby.",
    ]
    for i, line in enumerate(info):
        draw.text(xy(34, 1066 + DY + i * 17), line, font=font(10),
                  fill="#e8eaff")
    rounded(draw, (330, 1150 + DY, 606, 1184 + DY), 12, fill=ACCENT,
            outline=EDGE, width=S)
    centered(draw, img, 468, 1158 + DY,
             "ZAINSTALUJ WSZYSTKO", font(11, True),
             fill="#3a2d00", emoji="🚀", emoji_size=20)

    img.convert("RGB").save("podglad-gui.png", optimize=True)
    print("podglad-gui.png", img.size)


if __name__ == "__main__":
    main()
