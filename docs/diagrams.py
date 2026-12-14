"""The README's diagrams: docs/img/<name>.<lang>.svg — how the parts connect, the setups, how a song is made.

    python docs/diagrams.py

Plain SVG drawn here (no emoji, no external fonts), so GitHub shows it the same everywhere. GitHub shrinks a
1000-px picture to ≈830 px, hence the large type. The texts of every language sit in TEXT below; a new language is
one more entry there (keep the lines as short as the existing ones: SVG text does not wrap)."""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(__file__).resolve().parent / "img"
FONT = "Segoe UI, -apple-system, Helvetica, Arial, sans-serif"
BG, CARD, LINE, FG, MUTED = "#12141a", "#1b1e27", "#343a4c", "#e8eaf0", "#a3a8b8"
PINK, VIOLET, GOLD, ICON = "#ff4d8d", "#8f75ff", "#f5b942", "#c9ccd6"
TITLE, SUB = 16.5, 14

TEXT = {
    "ru": {
        "server": ("Компьютер с Cat RaOke", ["Windows 11: готовит", "песни, хранит", "библиотеку"]),
        "computer": ("Компьютер", ["с Cat RaOke"]),
        "wifi": "Домашняя Wi-Fi",
        "o_tv": ("Телевизор", ["плеер: бегущий текст, ноты, музыка", "(браузер ТВ или компьютер по HDMI)"]),
        "o_host": ("Ваш телефон или ноутбук", ["библиотека, добавление и правка", "песен, настройки (можно под PIN)"]),
        "o_guests": ("Телефоны гостей", ["выбрать песню и встать в очередь", "по QR-коду, ничего не ставя"]),
        "o_mics": ("Телефоны-микрофоны", ["Android: линия голоса над нотами", "и очки, до 4 певцов сразу"]),
        "tv": ("Телевизор", ["плеер в браузере ТВ", "(или компьютер", "по HDMI)"]),
        "tv_speakers": ("Телевизор", ["плеер в браузере,", "звук из колонок ТВ"]),
        "phones": ("Телефоны певцов", ["приложение Cat RaOke,", "до 4 штук"]),
        "p_air": "музыка из колонок",
        "p_back": "Wi-Fi: голос → линия голоса и очки на экране",
        "mixer": ("Микшер", ["музыка + голоса"]),
        "amp": ("Усилитель", ["для наушников:", "у каждого певца", "своя громкость"]),
        "speakers": ("Колонки для зала", ["по желанию"]),
        "mic": "Микрофон",
        "hp": "Наушники",
        "m_tvout": "аудиовыход",
        "legend": ["сеть (Wi-Fi или кабель)", "звук по проводу", "звук по воздуху"],
        "steps": [
            ("Песня", ["поиск по каталогу,", "ссылка YouTube,", "свой файл", "или номер USDB"]),
            ("Запись", ["с YouTube или", "ваш файл;", "громкость", "выравнивается"]),
            ("Голос и минус", ["нейросеть", "отделяет вокал", "от музыки — без", "видеокарты"]),
            ("Текст и ноты", ["ноты USDB, или", "текст по голосу,", "или распознавание", "Whisper"]),
            ("В библиотеке", ["оригинал, минус,", "вокал, обложка,", "ноты — папка", "UltraStar"]),
        ],
        "pipe_note": "В фоне, по очереди: 5–7 минут с готовыми нотами, 10–20 минут с автонотами.",
    },
    "en": {
        "server": ("Computer with Cat RaOke", ["Windows 11: prepares", "songs, keeps", "the library"]),
        "computer": ("Computer", ["with Cat RaOke"]),
        "wifi": "Home Wi-Fi",
        "o_tv": ("TV", ["the player: scrolling lyrics, notes,", "music (TV browser or a PC via HDMI)"]),
        "o_host": ("Your phone or laptop", ["library, adding and editing songs,", "settings (can be locked by a PIN)"]),
        "o_guests": ("Guests' phones", ["pick a song and join the queue", "by a QR code, nothing to install"]),
        "o_mics": ("Phones as microphones", ["Android: voices over the notes", "and scores, up to 4 singers"]),
        "tv": ("TV", ["the player in the", "TV's browser (or", "a PC via HDMI)"]),
        "tv_speakers": ("TV", ["the player in a browser,", "sound from TV speakers"]),
        "phones": ("Singers' phones", ["the Cat RaOke app,", "up to 4 of them"]),
        "p_air": "music from the speakers",
        "p_back": "Wi-Fi: the voice → voice lines and scores on screen",
        "mixer": ("Mixer", ["music + voices"]),
        "amp": ("Amplifier", ["for headphones:", "a volume knob", "for every singer"]),
        "speakers": ("Room speakers", ["optional"]),
        "mic": "Mic",
        "hp": "Headphones",
        "m_tvout": "audio out",
        "legend": ["network (Wi-Fi or cable)", "sound by wire", "sound through the air"],
        "steps": [
            ("Song", ["catalog search,", "a YouTube link,", "your own file", "or a USDB number"]),
            ("Recording", ["from YouTube", "or your file;", "loudness", "evened out"]),
            ("Voice / backing", ["a neural network", "splits vocals", "from music — no", "graphics card"]),
            ("Lyrics and notes", ["USDB notes, or", "lyrics fitted to", "the voice, or", "Whisper"]),
            ("In the library", ["original, backing,", "vocals, cover,", "notes — an", "UltraStar folder"]),
        ],
        "pipe_note": "In the background, one at a time: 5–7 min with ready notes, 10–20 min with auto notes.",
    },
}


# ---------------------------------------------------------------- drawing primitives

def text(x, y, s, size=SUB, color=FG, anchor="start", weight="normal") -> str:
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" text-anchor="{anchor}" font-weight="{weight}">'
            f'{escape(s)}</text>')


def lines(x, y, rows, size=SUB, color=MUTED, anchor="start", step=19) -> str:
    return "".join(text(x, y + i * step, r, size, color, anchor) for i, r in enumerate(rows))


def card(x, y, w, h, dashed=False) -> str:
    dash = ' stroke-dasharray="6 5"' if dashed else ""
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{CARD}" stroke="{LINE}" stroke-width="1.5"{dash}/>'


def g(inner: str) -> str:
    return f'<g fill="none" stroke="{ICON}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">{inner}</g>'


def i_pc(cx, cy):
    return g(f'<rect x="{cx - 30}" y="{cy - 24}" width="60" height="40" rx="4"/>'
             f'<path d="M{cx} {cy + 16}v8M{cx - 14} {cy + 26}h28"/>'
             f'<path d="M{cx - 18} {cy - 12}h22M{cx - 18} {cy - 4}h30M{cx - 18} {cy + 4}h14" stroke="{VIOLET}"/>')


def i_tv(cx, cy):
    return g(f'<rect x="{cx - 40}" y="{cy - 26}" width="80" height="46" rx="4"/>'
             f'<path d="M{cx - 24} {cy + 20}l-6 9M{cx + 24} {cy + 20}l6 9"/>'
             f'<path d="M{cx - 22} {cy - 6}h44" stroke="{PINK}" stroke-width="3"/>'
             f'<path d="M{cx - 16} {cy + 5}h32" stroke="{MUTED}"/>')


def i_phone(cx, cy):
    return g(f'<rect x="{cx - 14}" y="{cy - 26}" width="28" height="52" rx="6"/>'
             f'<circle cx="{cx}" cy="{cy + 19}" r="2" fill="{ICON}"/>'
             f'<path d="M{cx - 7} {cy - 12}h14M{cx - 7} {cy - 5}h10" stroke="{VIOLET}"/>')


def i_phones(cx, cy):
    return i_phone(cx - 18, cy) + i_phone(cx + 18, cy)


def i_router(cx, cy):
    return g(f'<rect x="{cx - 28}" y="{cy - 6}" width="56" height="18" rx="4"/>'
             f'<path d="M{cx - 18} {cy - 6}l-6 -18M{cx + 18} {cy - 6}l6 -18"/>'
             f'<circle cx="{cx - 14}" cy="{cy + 3}" r="1.6" fill="{VIOLET}" stroke="{VIOLET}"/>'
             f'<circle cx="{cx - 6}" cy="{cy + 3}" r="1.6" fill="{VIOLET}" stroke="{VIOLET}"/>')


def i_mic(cx, cy):
    return g(f'<rect x="{cx - 9}" y="{cy - 28}" width="18" height="24" rx="9"/>'
             f'<path d="M{cx - 9} {cy - 18}h18M{cx - 9} {cy - 12}h18" stroke-width="1.4"/>'
             f'<path d="M{cx - 6} {cy - 3}l2 28h8l2 -28"/>')


def i_mixer(cx, cy):
    out = f'<rect x="{cx - 46}" y="{cy - 28}" width="92" height="56" rx="6"/>'
    for k, (x, f) in enumerate(zip((-30, -10, 10, 30), (6, -4, 10, 0))):
        out += f'<circle cx="{cx + x}" cy="{cy - 15}" r="5"/>'
        out += f'<path d="M{cx + x} {cy - 3}v24"/>'
        col = PINK if k < 2 else VIOLET
        out += f'<rect x="{cx + x - 5}" y="{cy + 6 + f / 2}" width="10" height="5" rx="1.5" fill="{col}" stroke="{col}"/>'
    return g(out)


def i_amp(cx, cy):
    return g(f'<rect x="{cx - 38}" y="{cy - 17}" width="76" height="34" rx="5"/>'
             f'<circle cx="{cx - 20}" cy="{cy}" r="7"/><circle cx="{cx}" cy="{cy}" r="7"/>'
             f'<path d="M{cx - 20} {cy}l3 -5M{cx} {cy}l-3 -5"/>'
             f'<circle cx="{cx + 19}" cy="{cy}" r="4"/><circle cx="{cx + 30}" cy="{cy}" r="4"/>')


def i_headphones(cx, cy):
    return g(f'<path d="M{cx - 22} {cy + 8}v-6a22 22 0 0 1 44 0v6"/>'
             f'<rect x="{cx - 28}" y="{cy + 2}" width="12" height="20" rx="4" fill="{CARD}"/>'
             f'<rect x="{cx + 16}" y="{cy + 2}" width="12" height="20" rx="4" fill="{CARD}"/>')


def i_speakers(cx, cy):
    out = ""
    for x in (cx - 24, cx + 24):
        out += (f'<rect x="{x - 17}" y="{cy - 28}" width="34" height="56" rx="5"/>'
                f'<circle cx="{x}" cy="{cy + 8}" r="10"/><circle cx="{x}" cy="{cy - 15}" r="4"/>')
    return g(out)


def i_search(cx, cy):
    return g(f'<circle cx="{cx - 6}" cy="{cy - 6}" r="16"/><path d="M{cx + 6} {cy + 6}l14 14" stroke-width="3.5"/>')


def i_download(cx, cy):
    return g(f'<path d="M{cx} {cy - 26}v34M{cx - 12} {cy - 4}l12 12l12 -12"/>'
             f'<path d="M{cx - 26} {cy + 10}v10h52v-10"/>')


def i_split(cx, cy):
    return g(f'<path d="M{cx - 34} {cy}c6 -12 10 12 16 0s8 -10 12 0"/>'
             f'<path d="M{cx - 6} {cy}c8 0 10 -16 22 -16h14" stroke="{PINK}"/>'
             f'<path d="M{cx - 6} {cy}c8 0 10 16 22 16h14" stroke="{VIOLET}"/>')


def i_notes(cx, cy):
    return g(f'<ellipse cx="{cx - 12}" cy="{cy + 14}" rx="8" ry="6" fill="{GOLD}" stroke="{GOLD}"/>'
             f'<path d="M{cx - 4} {cy + 14}v-38l18 8" stroke="{GOLD}"/>'
             f'<path d="M{cx + 10} {cy - 2}h22M{cx + 10} {cy + 7}h22M{cx + 10} {cy + 16}h14"/>')


def i_folder(cx, cy):
    return g(f'<path d="M{cx - 30} {cy - 18}h20l6 7h34v35h-60z"/>'
             f'<path d="M{cx - 18} {cy + 4}h36M{cx - 18} {cy + 12}h24" stroke="{PINK}"/>')


def defs() -> str:
    out = "<defs>"
    for name, col in (("pink", PINK), ("violet", VIOLET), ("gold", GOLD)):
        out += (f'<marker id="a-{name}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="15" markerHeight="15" '
                f'markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{col}"/></marker>')
    return out + "</defs>"


def link(d: str, kind: str, both=False, dashed=False) -> str:
    col, extra = {"net": (VIOLET, ' stroke-dasharray="7 6"'), "wire": (PINK, ""),
                  "air": (GOLD, ' stroke-dasharray="1 7"')}[kind]
    if dashed:
        extra = ' stroke-dasharray="7 5"'
    m = {"net": "violet", "wire": "pink", "air": "gold"}[kind]
    start = f' marker-start="url(#a-{m})"' if both else ""
    width = 3.5 if kind == "air" else 2.6
    return (f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{width}" stroke-linecap="round"{extra}'
            f' marker-end="url(#a-{m})"{start}/>')


def pill(x, y, s, size=14) -> str:
    w = len(s) * size * 0.55 + 22
    return (f'<rect x="{x - w / 2}" y="{y - size - 4}" width="{w}" height="{size + 12}" rx="{(size + 12) / 2}" '
            f'fill="{BG}" stroke="{LINE}"/>' + text(x, y, s, size, FG, "middle"))


def legend(x, y, labels, kinds=("net", "wire", "air")) -> str:
    out = ""
    names = dict(zip(("net", "wire", "air"), labels))
    for k, kind in enumerate(kinds):
        out += link(f"M{x} {y + k * 24}h34", kind) + text(x + 46, y + k * 24 + 5, names[kind], 13.5, MUTED)
    return out


def svg(w, h, body) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'font-family="{FONT}">{defs()}<rect width="{w}" height="{h}" rx="16" fill="{BG}"/>{body}</svg>\n')


def node(x, y, w, h, icon, title, sub, dashed=False) -> str:
    cx = x + w / 2
    size = min(TITLE, round((w - 18) / (len(title) * 0.6), 1))  # a long title in a narrow card gets smaller
    return (card(x, y, w, h, dashed) + icon(cx, y + 46) + text(cx, y + 102, title, size, FG, "middle", "600")
            + lines(cx, y + 124, sub, SUB, MUTED, "middle"))


def row_node(x, y, w, h, icon, title, sub) -> str:
    return (card(x, y, w, h) + icon(x + 52, y + h / 2) + text(x + 104, y + 31, title, TITLE, FG, "start", "600")
            + lines(x + 104, y + 54, sub, SUB, step=20))


# ---------------------------------------------------------------- the diagrams

def overview(t) -> str:
    body = node(20, 130, 240, 190, i_pc, *t["server"])
    body += i_router(375, 225) + text(375, 266, t["wifi"], SUB, MUTED, "middle")
    body += link("M262 225H334", "net", both=True)
    rows = [("o_tv", i_tv), ("o_host", i_pc), ("o_guests", i_phone), ("o_mics", i_phones)]
    for k, (key, icon) in enumerate(rows):
        y = 20 + k * 104
        body += row_node(500, y, 480, 92, icon, *t[key])
        body += link(f"M418 225C460 225 450 {y + 46} 496 {y + 46}", "net")
    return svg(1000, 440, body)


def setup_phones(t) -> str:
    body = node(20, 40, 240, 190, i_pc, *t["server"])
    body += node(380, 40, 240, 190, i_tv, *t["tv_speakers"])
    body += node(740, 40, 240, 190, i_phones, *t["phones"])
    body += link("M262 112H376", "net") + pill(319, 98, "Wi-Fi")
    body += link("M622 112H736", "air") + text(679, 96, t["p_air"].split(" ", 1)[0], SUB, GOLD, "middle")
    body += text(679, 140, t["p_air"].split(" ", 1)[1], SUB, GOLD, "middle")
    body += link("M860 232C860 310 140 310 140 236", "net")
    body += pill(500, 305, t["p_back"])
    body += legend(20, 350, t["legend"], ("net", "air"))
    return svg(1000, 400, body)


def setup_mixer(t) -> str:
    body = node(15, 30, 170, 170, i_pc, *t["computer"])
    body += node(225, 30, 190, 170, i_tv, *t["tv"])
    body += node(520, 30, 180, 170, i_mixer, *t["mixer"])
    body += node(790, 30, 195, 170, i_amp, *t["amp"])
    body += node(225, 300, 190, 140, i_speakers, *t["speakers"], dashed=True)
    body += node(490, 300, 115, 120, i_mic, t["mic"] + " 1", [])
    body += node(615, 300, 115, 120, i_mic, t["mic"] + " 2", [])
    body += node(752, 300, 115, 120, i_headphones, t["hp"] + " 1", [])
    body += node(872, 300, 115, 120, i_headphones, t["hp"] + " 2", [])
    body += link("M187 100H221", "net")
    body += link("M417 100H516", "wire") + text(466, 88, t["m_tvout"], 13, PINK, "middle")
    body += link("M702 100H786", "wire")
    body += link("M548 298L593 204", "wire") + link("M672 298L628 204", "wire")
    body += link("M870 202L812 296", "wire") + link("M905 202L930 296", "wire")
    body += link("M560 202C540 260 360 240 330 296", "wire", dashed=True)
    body += legend(20, 470, t["legend"], ("net", "wire"))
    return svg(1000, 510, body)


def pipeline(t) -> str:
    icons = [i_search, i_download, i_split, i_notes, i_folder]
    body = ""
    for k, ((title, sub), icon) in enumerate(zip(t["steps"], icons)):
        x = 14 + k * 197
        body += node(x, 20, 180, 210, icon, title, sub)
        if k:
            body += link(f"M{x - 15} 125H{x - 3}", "wire")
    body += text(500, 266, t["pipe_note"], SUB, MUTED, "middle")
    return svg(1000, 290, body)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for lang, t in TEXT.items():
        for name, fn in (("overview", overview), ("setup-phones", setup_phones), ("setup-mixer", setup_mixer),
                         ("pipeline", pipeline)):
            (OUT / f"{name}.{lang}.svg").write_text(fn(t), encoding="utf-8")
            print(f"{name}.{lang}.svg")


if __name__ == "__main__":
    main()
