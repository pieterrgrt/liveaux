"""The picture of someone's year, for a link preview (1200 x 630) and for a story (1080 x 1920).

Only text: the year, the numbers and a few titles of what the owner went to, in the colours and the
typeface (Archivo, SIL OFL, see events/static/events/fonts/archivo-OFL.txt) of the site. No cover art.
"""

from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT = Path(__file__).with_name("Archivo-latin.ttf")

BACKGROUND = "#0a1048"
SURFACE = "#161e6b"
LINE = "#333d92"
TEXT = "#ffffff"
MUTED = "#b3bef5"
LIGHT = "#8fb4ff"
ACTION = "#ff4f00"

SIZES = {"link": (1200, 630), "story": (1080, 1920)}


@lru_cache(maxsize=32)
def _font(size, weight=700, width=100):
    font = ImageFont.truetype(str(FONT), size)
    font.set_variation_by_axes([weight, width])  # axes of the file: wght, wdth
    return font


def _printable(text):
    """The text without characters the Latin font lacks (they would show as boxes)."""
    return "".join(c for c in text if ord(c) <= 0x24F or 0x2010 <= ord(c) <= 0x2027 or c == "€").strip()


def _fit(draw, text, font, width):
    """The text, cut with an ellipsis where it would run past `width`."""
    text = _printable(text)
    if draw.textlength(text, font=font) <= width:
        return text
    while text and draw.textlength(text + "…", font=font) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def titles_for(entries, limit=4):
    """A few different titles: the highest rated first, then the earliest of the year."""
    ranked = sorted(entries, key=lambda e: (-(e.rating or 0), e.day))
    seen, titles = set(), []
    for entry in ranked:
        title = _printable(entry.display_title or "")
        if title and title.casefold() not in seen:
            seen.add(title.casefold())
            titles.append(title)
        if len(titles) == limit:
            break
    return titles


def _numbers(draw, x, y, columns, number_font, label_font, gap):
    for count, label in columns:
        draw.text((x, y), str(count), font=number_font, fill=ACTION if label == "Live" else LIGHT)
        number_width = draw.textlength(str(count), font=number_font)
        draw.text((x + number_width + 16, y + number_font.size * 0.52), label, font=label_font, fill=MUTED)
        x += number_width + draw.textlength(label, font=label_font) + gap


def _titles(draw, x, y, titles, font, step, width):
    for title in titles:
        draw.text((x, y), _fit(draw, title, font, width), font=font, fill=TEXT)
        y += step


def render_year(size, year, name, live, aux, titles):
    """PNG bytes. `size` is "link" or "story"; `aux` is None when the check-ins stay private."""
    width, height = SIZES[size]
    story = size == "story"
    image = Image.new("RGB", (width, height), BACKGROUND)
    draw = ImageDraw.Draw(image)
    columns = [(live, "Live")] + ([(aux, "Aux")] if aux else [])

    if story:
        margin, top = 90, 150
        inner = width - 2 * margin
        draw.text((margin, top), "liveaux", font=_font(52, 800), fill=TEXT)
        draw.rectangle((margin, top + 82, margin + 72, top + 88), fill=ACTION)
        draw.text((margin, top + 150), str(year), font=_font(360, 900, 90), fill=TEXT)
        name_font = _font(54, 600)
        draw.text((margin, top + 582), _fit(draw, f"{name} in review", name_font, inner), font=name_font, fill=MUTED)
        number_font = _font(190, 800, 90)
        _numbers(draw, margin, top + 712, columns, number_font, _font(48, 500), 90)
        line = top + 712 + int(number_font.size * 1.35)
        if titles:
            draw.line((margin, line, width - margin, line), fill=LINE, width=3)
            _titles(draw, margin, line + 40, titles[:4], _font(60, 600), 100, inner)
        footer = _font(40, 500)
    else:
        margin, top = 72, 56
        draw.text((margin, top), "liveaux", font=_font(38, 800), fill=TEXT)
        draw.rectangle((margin, top + 62, margin + 72, top + 67), fill=ACTION)
        draw.text((margin, top + 150), str(year), font=_font(200, 900, 90), fill=TEXT)
        left = 560 - margin
        name_font = _font(34, 600)
        draw.text((margin, top + 420), _fit(draw, f"{name} in review", name_font, left), font=name_font, fill=MUTED)
        column = 660
        number_font = _font(100, 800, 90)
        _numbers(draw, column, top + 20, columns, number_font, _font(30, 500), 48)
        line = top + 20 + int(number_font.size * 1.35)
        if titles:
            draw.line((column, line, width - margin, line), fill=LINE, width=3)
            _titles(draw, column, line + 28, titles[:4], _font(36, 600), 56, width - margin - column)
        footer = _font(26, 500)
    draw.text((margin, height - 56 - footer.size) if not story else (margin, height - 90 - footer.size), "liveaux.eu", font=footer, fill=MUTED)

    buffer = BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def render_log(size, name, live, aux, years, titles):
    """PNG bytes for the whole log. `size` is "link" or "story"; `aux` is None when the library stays private."""
    width, height = SIZES[size]
    story = size == "story"
    image = Image.new("RGB", (width, height), BACKGROUND)
    draw = ImageDraw.Draw(image)
    columns = [(live, "Live")] + ([(aux, "Aux")] if aux else [])
    since = f" since {min(years)}" if years else ""

    if story:
        margin, top = 90, 150
        inner = width - 2 * margin
        draw.text((margin, top), "liveaux", font=_font(52, 800), fill=TEXT)
        draw.rectangle((margin, top + 82, margin + 72, top + 88), fill=ACTION)
        number_font = _font(190, 800, 90)
        _numbers(draw, margin, top + 150, columns, number_font, _font(48, 500), 90)
        name_font = _font(54, 600)
        draw.text((margin, top + 582), _fit(draw, f"{name}{since}", name_font, inner), font=name_font, fill=MUTED)
        line = top + 712
        if titles:
            draw.line((margin, line, width - margin, line), fill=LINE, width=3)
            _titles(draw, margin, line + 40, titles[:4], _font(60, 600), 100, inner)
        footer = _font(40, 500)
    else:
        margin, top = 72, 56
        draw.text((margin, top), "liveaux", font=_font(38, 800), fill=TEXT)
        draw.rectangle((margin, top + 62, margin + 72, top + 67), fill=ACTION)
        number_font = _font(100, 800, 90)
        _numbers(draw, margin, top + 150, columns, number_font, _font(30, 500), 48)
        name_font = _font(34, 600)
        draw.text((margin, top + 420), _fit(draw, f"{name}{since}", name_font, 560 - margin), font=name_font, fill=MUTED)
        column = 660
        line = top + 20 + int(number_font.size * 1.35)
        if titles:
            draw.line((column, line, width - margin, line), fill=LINE, width=3)
            _titles(draw, column, line + 28, titles[:4], _font(36, 600), 56, width - margin - column)
        footer = _font(26, 500)
    draw.text((margin, height - 56 - footer.size) if not story else (margin, height - 90 - footer.size), "liveaux.eu", font=footer, fill=MUTED)

    buffer = BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()
