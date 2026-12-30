"""The MapleStory card. It does not use the page of the other games (cardkit's header and lists): it is laid out like the game itself,
with the character standing in a scene, the equipment window with every slot where the game has it, and the numbers in windows
beside it, in MapleStory's own typeface."""
import re

from PIL import Image, ImageDraw

from bot.games.cardkit import BOTTOM, GAP, HEIGHT, INK, S, WIDTH, X, Canvas, mix, open_image, rgb, trim

PAGE, WINDOW, TITLE, INSET, SLOT, FRAME = "#10141b", "#242d39", "#303b4a", "#1a212b", "#313c4a", "#46546a"
YELLOW, SOFT, EXP, EXP_BACK = "#ffd94a", "#a9b7c9", "#c3e02c", "#39432a"
GRADES = {"레전드리": "#8fdc4f", "유니크": "#ffbe2e", "에픽": "#a77bff", "레어": "#55c4f2"}    # the game's colours of the potential grades
LEFT, RIGHT, CELL = 272, 324, 80                        # widths of the character and number columns, size of an equipment slot
FOOTER = "데이터: 넥슨 오픈 API (게임 반영까지 약 15분) · 메이플스토리 서체: 넥슨"
LIST_HINT = "번호나 이름으로 고르면 됨 · 여기 없는 캐릭터는 이름을 직접 써주셈"
LIST_FOOTER = "데이터: 넥슨 · 메이플스토리 서체: 넥슨"
LIST_CELL, LIST_ROW, LIST_PAGE = 214, 282, 10           # the character list: one place, how high a row is, how many go on a picture
RANK_FOOTER = "데이터: 메이플스토리 공식 랭킹 · 메이플스토리 서체: 넥슨"
# the equipment window of the game, row by row: (slot in the API, name shown while it is empty)
WINDOW_SLOTS = ((("반지4", "반지"), None, ("모자", "모자"), None, ("엠블렘", "엠블렘")),
                (("반지3", "반지"), ("펜던트2", "펜던트"), ("얼굴장식", "얼굴"), None, ("뱃지", "뱃지")),
                (("반지2", "반지"), ("펜던트", "펜던트"), ("눈장식", "눈"), ("귀고리", "귀고리"), ("훈장", "훈장")),
                (("반지1", "반지"), ("무기", "무기"), ("상의", "상의"), ("어깨장식", "어깨"), ("보조무기", "보조")),
                (("포켓 아이템", "포켓"), ("벨트", "벨트"), ("하의", "하의"), ("장갑", "장갑"), ("망토", "망토")),
                (None, None, ("신발", "신발"), None, ("기계 심장", "심장")))
_CORE_ORDER = {"스킬 코어": 0, "마스터리 코어": 1, "강화 코어": 2, "공용 코어": 3}
# ability lines are sentences; the window has room for their point
_ABILITY = ((r"보스 몬스터 공격 시 데미지", "보스 데미지"), (r"일반 몬스터 공격 시 데미지", "일반 몹 데미지"), (r"상태 이상에 걸린 대상 공격 시 데미지", "상태이상 데미지"),
            (r"버프 스킬의 지속 시간", "버프 지속"), (r"스킬 사용 시 (\S+) 확률로 재사용 대기시간이 미적용", r"재사용 미적용 \1"),
            (r"패시브 스킬(?:의)?(?: 스킬)? 레벨이?", "패시브 레벨"), (r"다수 공격 스킬의 공격 대상이?", "공격 대상"), (r"아이템 드롭률", "아이템 드롭"), (r"\s*(?:증가|상승)$", ""))


def short_ability(text: str) -> str:
    for pattern, put in _ABILITY:
        text = re.sub(pattern, put, text.strip())
    return text


def short_set(name: str) -> str:
    """"에테르넬 세트(전사)" -> "에테르넬"."""
    return re.sub(r"\s*세트.*$", "", name).strip()


# --- pieces -----------------------------------------------------------------------------------------------------------------
def _shade(c: Canvas, box, color: str, alpha: float, r: float = 0) -> None:
    """A half-transparent box over what is already drawn."""
    x0, y0, x1, y1 = (round(v * S) for v in box)
    mask = Image.new("L", (x1 - x0, y1 - y0), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, x1 - x0 - 1, y1 - y0 - 1), r * S, fill=round(255 * alpha))
    c.img.paste(rgb(color), (x0, y0), mask)


def _outlined(c: Canvas, x: float, y: float, s: str, size: float, fill: str = "#ffffff", edge: str = "#26364d") -> None:
    """Text over the scene, readable on sky and grass alike."""
    for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (-1.4, -1.4), (1.4, -1.4), (-1.4, 1.4), (1.4, 1.4)):
        c.text((x + dx, y + dy), s, size, True, edge)
    c.text((x, y), s, size, True, fill)


def _window(c: Canvas, box, title: str) -> float:
    """A window of the game: a title strip over a body. Returns where its content starts."""
    x0, y0, x1, y1 = box
    c.rect(box, FRAME, 12)
    c.rect((x0 + 1.5, y0 + 1.5, x1 - 1.5, y1 - 1.5), WINDOW, 11)
    c.rect((x0 + 1.5, y0 + 1.5, x1 - 1.5, y0 + 38), TITLE, 11)
    c.rect((x0 + 1.5, y0 + 24, x1 - 1.5, y0 + 38), TITLE)
    c.text(((x0 + x1) / 2, y0 + 20), title, 23, True, YELLOW, "mm")
    return y0 + 46


def _lines(c: Canvas, x: float, y: float, w: float, step: float, rows: list[tuple[str, str]]) -> None:
    """Name on the left, number on the right, one under the other."""
    for i, (label, value) in enumerate(rows):
        cy = y + (i + 0.5) * step
        used = c.text((x, cy), label, 21, False, SOFT)
        c.text((x + w, cy), value, 23, True, INK, "rm", w - used - 12)


def _pixels(data: bytes | None, room: float, most: int) -> Image.Image | None:
    """A sprite enlarged by whole pixels to at most `room` (logical) pixels, so that it stays crisp."""
    img = open_image(data)
    if img is None:
        return None
    img = trim(img)
    k = room * S / max(img.size)
    if k < 1:
        return img.convert("RGBa").resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.LANCZOS).convert("RGBA")
    k = min(most, int(k))
    return img.resize((img.width * k, img.height * k), Image.NEAREST)


def _meadow(w: int, h: int, ground: int, across: int | None = None) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    """A meadow under a blue sky. across: how wide one set of clouds and hills is (else all of it); a wider meadow repeats them."""
    across = across or w
    top, low = rgb("#5fb0ef"), rgb("#d9f2ff")
    view = Image.frombytes("RGB", (1, h), bytes(round(a + (b - a) * min(1, j / ground)) for j in range(h) for a, b in zip(top, low))).resize((w, h))
    d = ImageDraw.Draw(view)
    for at in range(0, w, across):
        for cx, cy, k in ((0.80, 0.36, 1.0), (0.13, 0.50, 0.8)):                          # clouds
            for dx, dy, r in ((-0.10, 0.012, 0.055), (0, -0.012, 0.085), (0.10, 0.008, 0.06), (0.04, 0.03, 0.06), (-0.05, 0.03, 0.06)):
                d.ellipse((at + (cx + (dx - r) * k) * across, cy * h + (dy - r) * k * across, at + (cx + (dx + r) * k) * across, cy * h + (dy + r) * k * across), fill="#ffffff")
    for cx, top_y, rx, color in ((0.18, 0.60, 0.55, "#a5dba0"), (0.86, 0.64, 0.60, "#86cb86")):   # hills
        for at in range(0, w, across):
            d.ellipse((at + (cx - rx) * across, top_y * h, at + (cx + rx) * across, (top_y + 0.9) * h), fill=color)
    d.rectangle((0, ground, w, h), fill="#7a5233")                                        # soil with its grass edge
    d.rectangle((0, ground + round(0.13 * h), w, h), fill="#6a4529")
    blade = round(across / 22)
    for i in range(-1, w // blade + 2):
        d.ellipse((i * blade, ground - round(0.02 * h), (i + 1.25) * blade, ground + round(0.055 * h) + (i % 3) * 3), fill="#5aa630")
    d.rectangle((0, ground - round(0.012 * h), w, ground + round(0.018 * h)), fill="#7fce45")
    return view, d


def _body(img: Image.Image) -> tuple[int, int, int, int]:
    """Where the character itself is in its picture, without glows around it."""
    return img.getchannel("A").point(lambda a: 255 if a > 200 else 0).getbbox() or (0, 0, *img.size)


def _scene(c: Canvas, box, sprite: bytes | None, level: str, line: str, name: str, guild: str = "") -> None:
    """The character on a meadow under a blue sky: level and job in the sky, name tag at their feet as in the game."""
    x0, y0, x1, y1 = (round(v * S) for v in box)
    w, h = x1 - x0, y1 - y0
    ground = round(h * 0.76)
    view, d = _meadow(w, h, ground)
    img = open_image(sprite)
    if img is not None:
        solid = _body(img)
        room = ground - 84 * S                                                            # below the two lines of text
        k = max(1, min(6, int(room / (solid[3] - solid[1])), int(0.94 * w / (solid[2] - solid[0]))))
        img = img.resize((img.width * k, img.height * k), Image.NEAREST)
        d.ellipse((w / 2 - 0.2 * w, ground - 0.016 * h, w / 2 + 0.2 * w, ground + 0.022 * h), fill="#5b9f2f")
        view.paste(img, (round(w / 2 - (solid[0] + solid[2]) / 2 * k), round(ground + 0.004 * h - solid[3] * k)), img)
    c.img.paste(view, (x0, y0), c._mask(w, h, 12))
    bx0, by0, bx1, by1 = box
    _outlined(c, bx0 + 14, by0 + 27, level, 34)
    _outlined(c, bx0 + 15, by0 + 60, c.fit(line, 21, True, bx1 - bx0 - 30), 21)
    tags = [t for t in (name, guild) if t]
    y = by0 + h / S * 0.76 + 16 - (0 if len(tags) > 1 else -8)
    for i, tag in enumerate(tags):
        size = 23 if i == 0 else 21
        tag = c.fit(tag, size, i == 0, bx1 - bx0 - 40)
        half = c.width(tag, size, i == 0) / 2 + 10
        mid = (bx0 + bx1) / 2
        _shade(c, (mid - half, y, mid + half, y + 29), "#000000", 0.66, 5)
        c.text((mid, y + 14), tag, size, i == 0, INK, "mm")
        y += 32


def _gear_slot(c: Canvas, x: float, y: float, slot: tuple[str, str], item: dict | None, icon: bytes | None) -> None:
    box = (x, y, x + CELL, y + CELL)
    if item is None:
        c.rect(box, mix(WINDOW, SLOT, 0.55), 9)
        c.text((x + CELL / 2, y + CELL / 2), slot[1], 21, False, mix(WINDOW, SOFT, 0.55), "mm", CELL - 8)
        return
    grade, more, stars = GRADES.get(item["grade"]), GRADES.get(item["more"]), item["stars"]
    c.rect(box, grade or FRAME, 9)
    edge = 3 if grade else 1.5
    c.rect((x + edge, y + edge, x + CELL - edge, y + CELL - edge), mix(SLOT, grade, 0.16) if grade else SLOT, 7)
    foot = 25 if stars else 0
    img = _pixels(icon, CELL - 14 - foot * 0.55, 3)
    if img is not None:
        c.img.paste(img, (round((x + CELL / 2) * S - img.width / 2), round((y + (CELL - foot) / 2 + 1) * S - img.height / 2)), img)
    else:
        c.text((x + CELL / 2, y + (CELL - foot) / 2), slot[1], 21, False, SOFT, "mm", CELL - 10)
    if stars:
        _shade(c, (x + edge, y + CELL - foot - edge, x + CELL - edge, y + CELL - edge), "#0b0e13", 0.78, 6)
        c.text((x + CELL / 2, y + CELL - foot / 2 - edge), f"★{stars}", 21, True, YELLOW, "mm")
    if more:                                                                              # the additional potential: a dot in the corner
        c.circle(x + CELL - 13, y + 13, 7, "#0b0e13")
        c.circle(x + CELL - 13, y + 13, 5, more)


# --- the cards ----------------------------------------------------------------------------------------------------------------
def draw(ch: dict, sprite: bytes | None, gear_icons: dict[str, bytes], core_icons: dict[str, bytes]) -> bytes:
    """ch: maplechar.view()'s record. gear_icons: slot -> picture; core_icons: HEXA core name -> picture."""
    c = Canvas(WIDTH, HEIGHT, PAGE, "maple")
    x0, x1 = X, X + LEFT                                                                  # --- the character
    _scene(c, (x0, X, x1, 336), sprite, f"Lv.{ch['level']}", " · ".join(p for p in (ch["job"], ch["world"]) if p), ch["name"], ch["guild"])
    c.rect((x0, 344, x1, 372), EXP_BACK, 7)
    if ch["exp"] > 0:
        c.rect((x0, 344, x0 + max(14, LEFT * min(1, ch["exp"] / 100)), 372), "#7c9414", 7)
    c.text(((x0 + x1) / 2, 358), f"EXP {ch['exp']:.2f}%", 21, True, "#f4ffd0", "mm")
    c.rect((x0, 380, x1, 470), "#1f5f8f", 12)
    c.rect((x0 + 1.5, 381.5, x1 - 1.5, 468.5), "#174a72", 11)
    c.text(((x0 + x1) / 2, 403), "전투력", 21, False, "#bfe3ff", "mm")
    c.text(((x0 + x1) / 2, 440), ch["power"] or "-", 34, True, "#fff3c4", "mm", LEFT - 24)
    c.rect((x0, 478, x1, BOTTOM), FRAME, 12)
    c.rect((x0 + 1.5, 479.5, x1 - 1.5, BOTTOM - 1.5), WINDOW, 11)
    _lines(c, x0 + 16, 484, LEFT - 32, (BOTTOM - 490) / max(4, len(ch["records"])), ch["records"])

    gx0, gx1 = x1 + GAP, WIDTH - X - RIGHT - GAP                                          # --- the equipment
    y = _window(c, (gx0, X, gx1, BOTTOM), "장비")
    left = (gx0 + gx1) / 2 - (5 * CELL + 4 * 7) / 2
    for r, line in enumerate(WINDOW_SLOTS):
        for k, slot in enumerate(line):
            if slot:
                _gear_slot(c, left + k * (CELL + 7), y + r * (CELL + 6), slot, ch["gear"].get(slot[0]), gear_icons.get(slot[0]))
    y += 6 * (CELL + 6) + 2
    c.rect((gx0 + 12, y, gx1 - 12, BOTTOM - 12), INSET, 8)
    half = (BOTTOM - 12 - y) / 2
    if ch["sets"]:
        c.text((gx0 + 26, y + half * 0.52 + 2), "세트", 21, False, SOFT)
        c.text((gx0 + 74, y + half * 0.52 + 2), ch["sets"], 21, True, INK, max_w=gx1 - gx0 - 100)
    x = gx0 + 26
    foot = y + (half * 1.44 if ch["sets"] else half)
    x += c.text((x, foot), "테두리 잠재 · 점 에디", 21, False, SOFT) + 14
    for grade, color in GRADES.items():
        c.circle(x + 6, foot, 6, color)
        x += 16 + c.text((x + 16, foot), grade[:2], 21, False, SOFT) + 8

    rx = WIDTH - X - RIGHT                                                                # --- the numbers
    y = _window(c, (rx, X, WIDTH - X, 306), "스탯")
    _lines(c, rx + 16, y, RIGHT - 32, (306 - 6 - y) / max(7, len(ch["stats"])), ch["stats"])
    y = _window(c, (rx, 314, WIDTH - X, 468), "어빌리티")
    for i, (text, grade) in enumerate(ch["ability"][:3]):
        color, cy = GRADES.get(grade, SOFT), y + 17 + i * 35
        c.rect((rx + 12, cy - 15, WIDTH - X - 12, cy + 15), mix(WINDOW, color, 0.3), 6)
        c.text((rx + 24, cy), text, 21, True, mix(color, "#ffffff", 0.55), max_w=RIGHT - 48)
    if not ch["ability"]:
        c.text((rx + RIGHT / 2, y + 52), "어빌리티가 없음", 21, False, SOFT, "mm")
    y = _window(c, (rx, 476, WIDTH - X, BOTTOM), "HEXA 매트릭스")
    cores = sorted(ch["cores"], key=lambda k: (_CORE_ORDER.get(k["type"], 9), -k["level"]))
    if not cores:
        c.text((rx + RIGHT / 2, (y + BOTTOM) / 2), "HEXA 코어가 없음", 21, False, SOFT, "mm")
    elif any(k["name"] in core_icons for k in cores):
        step = (RIGHT - 24) / 5
        for i, k in enumerate(cores[:10]):
            cx, cy = rx + 12 + (i % 5 + 0.5) * step, y + 24 + (i // 5) * 74
            c.rect((cx - 24, cy - 24, cx + 24, cy + 24), SLOT, 7)
            c.icon(core_icons.get(k["name"]), cx, cy, 42)
            c.text((cx, cy + 36), k["level"], 21, True, YELLOW, "mm")
    else:
        _lines(c, rx + 16, y, RIGHT - 32, (BOTTOM - 6 - y) / 4, [(c.fit(k["name"], 21, False, 214), f"Lv.{k['level']}") for k in cores[:4]])
    c.text((WIDTH / 2, BOTTOM + 18), FOOTER, 21, False, SOFT, "mm", WIDTH - 40)
    return c.png()


def draw_ranking(d: dict, sprite: bytes | None) -> bytes:
    """All the official ranking page knows, for a bot without a Nexon key: the character in the same scene, two windows wide."""
    w, foot = 700, 316
    c = Canvas(w, foot + 36, PAGE, "maple")
    _scene(c, (X, X, X + LEFT, foot), sprite, f"Lv.{d['level']}", d["job"], d["name"])
    x = X + LEFT + GAP
    y = _window(c, (x, X, w - X, foot), "캐릭터 정보")
    rank = str(d["rank"])
    rows = [("이름", d["name"]), ("직업", d["job"]), ("레벨", f"Lv.{d['level']}"), ("월드 랭킹", f"{int(rank.replace(',', '')):,}위" if rank.replace(",", "").isdigit() else f"{rank}위")]
    step = (foot - 10 - y) / len(rows)
    for i, (label, value) in enumerate(rows):
        cy = y + (i + 0.5) * step
        c.rect((x + 12, cy - step / 2 + 3, w - X - 12, cy + step / 2 - 3), INSET, 8)
        used = c.text((x + 28, cy), label, 22, False, SOFT)
        c.text((w - X - 28, cy), value, 27, True, YELLOW if i == 3 else INK, "rm", w - 2 * X - LEFT - GAP - used - 76)
    c.text((w / 2, foot + 18), RANK_FOOTER, 21, False, SOFT, "mm", w - 24)
    return c.png()


def draw_list(people: list[dict], owner: str, first: int = 1) -> bytes:
    """Whose character is it to be? They stand in rows as on the game's character selection, each with a number on a wooden sign.
    people: maplechar.lineup()'s records, LIST_PAGE at most; first: the number of the first one."""
    cols = len(people) if len(people) <= 5 else (len(people) + 1) // 2
    rows = [people[i:i + cols] for i in range(0, len(people), cols)]
    inner = max(cols, 3) * LIST_CELL
    w, foot = inner + 18 + 2 * X, X + 46 + len(rows) * (LIST_ROW + GAP) + 1
    c = Canvas(w, foot + 62, PAGE, "maple")
    y = _window(c, (X, X, w - X, foot), c.fit(f"{owner} 캐릭터 선택", 23, True, inner - 40))
    worlds = len({p["world"] for p in people if p["world"]}) > 1                          # said only where it tells them apart
    for r, line in enumerate(rows):
        _stand(c, (X + 9, y + r * (LIST_ROW + GAP)), inner, line, first + r * cols, worlds)
    c.text((w / 2, foot + 19), LIST_HINT, 22, True, YELLOW, "mm", w - 24)
    c.text((w / 2, foot + 46), LIST_FOOTER, 21, False, SOFT, "mm", w - 24)
    return c.png()


def _stand(c: Canvas, at: tuple[float, float], inner: float, line: list[dict], first: int, worlds: bool) -> None:
    """One row of the character list on its meadow."""
    x0, top = at
    ground = round(LIST_ROW * 0.80 * S)
    view, d = _meadow(inner * S, LIST_ROW * S, ground, round(1.5 * LIST_CELL * S))
    left = (inner - len(line) * LIST_CELL) / 2
    for i, p in enumerate(line):
        mid = round((left + (i + 0.5) * LIST_CELL) * S)
        d.ellipse((mid - 56 * S, ground - 5 * S, mid + 56 * S, ground + 7 * S), fill="#5b9f2f")
        img = open_image(p["sprite"])
        if img is None:
            continue
        solid = _body(img)
        k = min(3, (ground - 10 * S) / (solid[3] - solid[1]), 1.1 * LIST_CELL * S / (solid[2] - solid[0]))   # all of them as large as each other, as in the game
        size = round(img.width * k), round(img.height * k)
        img = img.resize(size, Image.NEAREST) if k == 3 else img.convert("RGBa").resize(size, Image.LANCZOS).convert("RGBA")
        view.paste(img, (round(mid - (solid[0] + solid[2]) / 2 * k), round(ground + 2 * S - solid[3] * k)), img)
    c.img.paste(view, (round(x0 * S), round(top * S)), c._mask(inner * S, LIST_ROW * S, 9))
    for i, p in enumerate(line):
        x, number = x0 + left + i * LIST_CELL, str(first + i)
        mid = x + LIST_CELL / 2
        c.rect((x + 10, top + 10, x + 54, top + 50), "#5a3a1e", 8)                        # the sign
        c.rect((x + 12, top + 12, x + 52, top + 48), "#a8713a", 7)
        c.rect((x + 12, top + 12, x + 52, top + 30), "#b98046", 7)
        _outlined(c, x + 32 - c.width(number, 25, True) / 2, top + 30, number, 25, "#fff3c4", "#4a2d14")
        known = [(f"Lv.{p['level']}", 25)] if p["level"] else []
        known += [(text, 21) for text in (p["job"], p["world"] if worlds else "") if text]
        for j, (text, size) in enumerate(known):
            _outlined(c, x + 62, top + 23 + 25 * j, c.fit(text, size, True, LIST_CELL - 68), size)
        name = c.fit(p["name"], 22, True, LIST_CELL - 26)
        half = c.width(name, 22, True) / 2 + 9
        _shade(c, (mid - half, top + LIST_ROW - 42, mid + half, top + LIST_ROW - 12), "#000000", 0.66, 5)
        c.text((mid, top + LIST_ROW - 27), name, 22, True, INK, "mm")
