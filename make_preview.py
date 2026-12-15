#!/usr/bin/env python3
"""Generuje wierny podgląd nowego GUI BananVoice do podglad-gui.png."""
from PIL import Image, ImageDraw, ImageFont

S = 2  # skala renderowania względem okna 640x920
W, H = 640 * S, 1140 * S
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
    draw.text(xy(76, 186), "WYŁĄCZONY — wybierz mikrofon i kliknij START",
              font=font(12, True), fill=FG)
    rounded(draw, (32, 228, 608, 240), 6, fill="#11163a")
    rounded(draw, (32, 228, 190, 240), 6, fill=GREEN)

    # Urządzenia.
    card(draw, 264, 382)
    img.alpha_composite(emoji_image("🎙️", 20), xy(34, 280))
    img.alpha_composite(emoji_image("🔊", 20), xy(34, 324))
    draw.text(xy(58, 282), "Mikrofon", font=font(11, True), fill=FG)
    draw.text(xy(58, 326), "Wyjście", font=font(11, True), fill=FG)
    for y, value in [(274, "Mikrofon (Realtek Audio)"),
                     (318, "CABLE Input (VB-Audio Virtual Cable)")]:
        rounded(draw, (150, y, 606, y + 34), 9, fill="#12163a",
                outline=EDGE, width=S)
        draw.text(xy(162, y + 8), value, font=font(11), fill=FG)
        draw.polygon([xy(582, y + 13), xy(594, y + 13), xy(588, y + 21)],
                     fill=ACCENT)
    rounded(draw, (396, 356, 606, 394 - 18), 12, fill=BUTTON,
            outline=EDGE, width=S)
    centered(draw, img, 501, 360, "↻  Odśwież urządzenia", font(10, True))

    # Głosy.
    draw.text(xy(20, 396), "Wybierz głos", font=font(15, True), fill=FG)
    draw.text(xy(20, 420), "Kliknij duży przycisk — zmiana jest płynna.",
              font=font(10), fill=MUTED)
    voices = [
        ("🕶️", "Hacker"), ("👶", "Dziecko"), ("🔊", "Bardzo niski"),
        ("🎈", "Wysoki"), ("🤖", "Robot"), ("😈", "Demon"),
        ("🐿️", "Wiewiórka"), ("📻", "Radio"), ("👽", "Kosmita"),
        ("🙂", "Normalny"),
    ]
    left, top, gap = 20, 444, 8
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

    # Suwaki i odsłuch.
    card(draw, 714, 902)
    draw.text(xy(62, 728), "Wysokość głosu: +0 półtonów",
              font=font(11, True), fill=FG)
    img.alpha_composite(emoji_image("🎚️", 20), xy(36, 726))
    slider(draw, 756, 0.5, "niżej  −12", "+12  wyżej")
    draw.text(xy(62, 790), "Echo: 35%", font=font(11, True), fill=FG)
    img.alpha_composite(emoji_image("🔁", 20), xy(36, 788))
    slider(draw, 818, 0.41, "bez echa", "dużo echa")
    # Przełącznik odsłuchu.
    rounded(draw, (36, 856, 94, 888), 16, fill=GREEN, outline=EDGE, width=S)
    draw.ellipse(box(68, 859, 91, 885), fill="#ffffff")
    draw.text(xy(104, 862), "Słyszę siebie w słuchawkach (odsłuch)",
              font=font(11), fill=FG)

    # START i nagrywanie.
    rounded(draw, (20, 914, 314, 980), 20, fill=GREEN, outline=ACCENT,
            width=2 * S)
    centered(draw, img, 167, 932, "▶   START", font(18, True),
             fill=DARK_TEXT)
    rounded(draw, (326, 914, 620, 980), 20, fill=BUTTON, outline=EDGE,
             width=S)
    centered(draw, img, 473, 935, "●  Nagrywaj WAV", font(12, True))

    # Instrukcja VB-CABLE.
    card(draw, 992, 1124)
    img.alpha_composite(emoji_image("🎧", 20), xy(34, 1004))
    draw.text(xy(60, 1006), "Discord i gry — VB-CABLE",
              font=font(11, True), fill=ACCENT)
    info = [
        "1. Zainstaluj darmowy VB-CABLE i zrestartuj komputer.",
        "2. W BananVoice jako Wyjście wybierz „CABLE Input” i kliknij START.",
        "3. W Discordzie jako mikrofon wybierz „CABLE Output”.",
        "Używaj słuchawek, żeby nie było sprzężenia.",
    ]
    for i, line in enumerate(info):
        draw.text(xy(34, 1032 + i * 17), line, font=font(10),
                  fill="#e8eaff")
    rounded(draw, (386, 1100 - 16, 606, 1118), 12, fill=BUTTON,
            outline=EDGE, width=S)
    centered(draw, img, 496, 1092, "Pobierz VB-CABLE  ↗", font(10, True))

    img.convert("RGB").save("podglad-gui.png", optimize=True)
    print("podglad-gui.png", img.size)


if __name__ == "__main__":
    main()
