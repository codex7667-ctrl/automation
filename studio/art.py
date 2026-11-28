"""Draw the episode at a fixed design size; the writer supplies copy and gesture cues."""

import math
import os
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

from .project import PROPS

W, H = 540, 960
INK, PAPER, MUTED = "#142639", "#fbf3df", "#a2bec4"
GOLD, MINT, SHADE = "#ffc96c", "#89d7c7", "#35495e"


@lru_cache(maxsize=48)
def font(size, bold=False):
    filename = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    choices = [
        os.getenv("STUDIO_FONT_BOLD" if bold else "STUDIO_FONT"),
        Path("/usr/share/fonts/truetype/dejavu") / filename,
        Path("/usr/share/fonts/dejavu") / filename,
        "C:/Windows/Fonts/" + ("arialbd.ttf" if bold else "arial.ttf"),
    ]
    for path in choices:
        if path and Path(path).is_file():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def wrap(text, face, width):
    lines = []
    for word in text.split():
        if lines and face.getlength(lines[-1] + " " + word) <= width:
            lines[-1] += " " + word
        else:
            lines.append(word)
    return lines


def moon(draw, x, y, r, lit):
    """lit runs from 0 (new) to 1 (full); place the bright limb on the right."""
    draw.ellipse((x - r, y - r, x + r, y + r), fill=SHADE, outline=MUTED, width=2)
    for dy in range(-r + 1, r):
        edge = math.sqrt(r * r - dy * dy)
        draw.line((x + edge * (1 - 2 * lit), y + dy, x + edge, y + dy), fill=PAPER)


def stick(draw, x, y, action, t):
    swing = math.sin(t * 3.4)
    if action == "walk":
        x += int(18 * swing)
    draw.ellipse((x - 29, y - 108, x + 29, y - 50), fill=GOLD)
    draw.ellipse((x + 6, y - 86, x + 10, y - 82), fill=INK)
    draw.arc((x - 3, y - 85, x + 19, y - 67), 10, 95, fill=INK, width=2)
    draw.line([(x, y - 49), (x - 4, y + 20)], fill=PAPER, width=8)
    stride = int(12 * swing) if action == "walk" else 0
    for end in (x - 25 - stride, x + 24 + stride):
        draw.line([(x - 4, y + 18), (end, y + 65)], fill=PAPER, width=7)
    lift = int(14 * swing)
    draw.line(
        [
            (x, y - 30),
            (x - 20, y - 7),
            (x - 33, y - 20 if action == "compare" else y + 4),
        ],
        fill=MINT,
        width=6,
    )
    draw.line(
        [(x, y - 32), (x + 23, y - 18), (x + 52, y - 38 + lift)], fill=MINT, width=6
    )
    draw.ellipse((x + 48, y - 42 + lift, x + 56, y - 34 + lift), fill=GOLD)


def base(episode, scene, index):
    im = Image.new("RGB", (W, H), INK)
    d = ImageDraw.Draw(im)
    d.line((45, 83, 490, 83), fill=SHADE, width=2)
    d.text(
        (46, 44),
        episode["channel"]["name"].upper()[:28],
        font=font(20, True),
        fill=MINT,
    )
    heading = scene["heading"]
    size = 46
    while size > 26 and (
        len(wrap(heading, font(size, True), 444)) > 2
        or any(font(size, True).getlength(w) > 444 for w in heading.split())
    ):
        size -= 2
    d.multiline_text(
        (44, 109),
        "\n".join(wrap(heading, font(size, True), 444)),
        font=font(size, True),
        fill=PAPER,
        spacing=3,
    )
    for k in range(36):
        x, y = 48 + (k * 127) % 442, 265 + (k * 73) % 309
        d.ellipse((x, y, x + 2, y + 2), fill=SHADE)
    d.line((45, 625, 491, 625), fill=SHADE, width=2)
    d.text((46, 646), scene["label"], font=font(22, True), fill=MINT)
    d.rounded_rectangle((35, 714, 505, 883), radius=18, fill=PAPER)
    count = len(episode["scenes"])
    for k in range(count):
        x = 46 + k * 448 / count
        d.line(
            (x, 910, x + 448 / count - 7, 910),
            fill=GOLD if k <= index else SHADE,
            width=4,
        )
    return im


def prop(draw, name, t, progress):
    x, y = 311, 390
    if name == "rocket":
        y += int(25 - 50 * progress)
        draw.polygon(
            [
                (x, y - 89),
                (x - 26, y - 38),
                (x - 24, y + 35),
                (x + 24, y + 35),
                (x + 26, y - 38),
            ],
            fill=PAPER,
        )
        draw.ellipse((x - 12, y - 30, x + 12, y - 6), fill=MINT, outline=INK, width=3)
        for side in (-1, 1):
            draw.polygon(
                [(x + side * 22, y), (x + side * 48, y + 44), (x + side * 22, y + 35)],
                fill=MINT,
            )
        draw.polygon(
            [
                (x - 15, y + 38),
                (x, y + 70 + int(9 * math.sin(9 * t))),
                (x + 15, y + 38),
            ],
            fill=GOLD,
        )
    elif name == "orbit":
        draw.ellipse((x - 102, y - 53, x + 102, y + 53), outline=MUTED, width=2)
        draw.ellipse((x - 32, y - 32, x + 32, y + 32), fill=MINT)
        a = progress * math.tau
        px, py = x + int(102 * math.cos(a)), y + int(53 * math.sin(a))
        draw.ellipse((px - 12, py - 12, px + 12, py + 12), fill=PAPER)
    elif name == "sun":
        draw.ellipse((x - 45, y - 45, x + 45, y + 45), fill=GOLD)
        for k in range(12):
            a = k * math.tau / 12 + t / 12
            dx, dy = math.cos(a), math.sin(a)
            draw.line(
                (x + 58 * dx, y + 58 * dy, x + 81 * dx, y + 81 * dy), fill=GOLD, width=4
            )
    elif name == "wave":
        for offset, color in ((0, MINT), (18, MUTED)):
            points = [
                (i, y + offset + int(34 * math.sin((i - 170) / 30 - t * 2)))
                for i in range(173, 458, 3)
            ]
            draw.line(points, fill=color, width=4)
    elif name == "mountain":
        draw.polygon(
            [(150, 452), (238, 340), (286, 392), (351, 289), (465, 452)],
            fill=SHADE,
            outline=MUTED,
            width=3,
        )
        draw.polygon(
            [(316, 345), (351, 289), (387, 343), (357, 329), (341, 341)], fill=PAPER
        )
        draw.ellipse(
            (205 + int(progress * 35), 298, 230 + int(progress * 35), 323), fill=GOLD
        )
    elif name == "rover":
        # The wheel angle follows distance travelled so the wheels roll with the chassis.
        distance = 78 * progress
        x = int(x - 40 + distance)
        ground = y + 54
        draw.line((170, ground, 462, ground), fill=MUTED, width=2)
        for cx in (x - 46, x + 46):
            cy, radius = ground - 22, 22
            draw.ellipse(
                (cx - radius, cy - radius, cx + radius, cy + radius),
                outline=PAPER,
                width=4,
            )
            for spoke in range(6):
                angle = spoke * math.tau / 6 + distance / radius
                draw.line(
                    (cx, cy, cx + 18 * math.cos(angle), cy + 18 * math.sin(angle)),
                    fill=MUTED,
                    width=2,
                )
        draw.polygon(
            [(x - 65, y + 2), (x + 58, y + 2), (x + 48, y + 15), (x - 47, y + 15)],
            fill=GOLD,
        )
        for seat in (x - 27, x + 5):
            draw.line(
                [(seat - 7, y - 24), (seat, y - 4), (seat + 15, y - 4)],
                fill=PAPER,
                width=5,
            )
        draw.line((x + 44, y, x + 44, y - 45), fill=MINT, width=3)
        draw.rectangle((x + 32, y - 55, x + 53, y - 44), fill=MINT)
        draw.polygon(
            [(x + 53, y - 53), (x + 63, y - 57), (x + 63, y - 42), (x + 53, y - 46)],
            fill=PAPER,
        )
    elif name == "lander":
        draw.line((169, y + 70, 460, y + 70), fill=MUTED, width=2)
        for side in (-1, 1):
            foot = x + side * 78
            draw.line(
                [(x + side * 29, y + 16), (foot, y + 66), (foot + side * 11, y + 66)],
                fill=PAPER,
                width=4,
            )
        draw.polygon(
            [(x - 41, y + 6), (x + 41, y + 6), (x + 32, y + 34), (x - 31, y + 34)],
            fill=GOLD,
        )
        lift = int(56 * progress**2)
        top = y - lift
        draw.polygon(
            [
                (x - 37, top + 4),
                (x - 40, top - 25),
                (x - 10, top - 51),
                (x + 27, top - 44),
                (x + 39, top + 4),
            ],
            fill=PAPER,
        )
        draw.polygon(
            [(x - 23, top - 24), (x - 6, top - 38), (x - 3, top - 15)], fill=INK
        )
        draw.line((x + 14, top - 43, x + 23, top - 67), fill=MINT, width=3)
    elif name == "satellite":
        x += int(math.sin(t) * 13)
        for step in (-1, 1):
            a, b = sorted((x + step * 36, x + step * 98))
            draw.rectangle((a, y - 22, b, y + 20), fill=SHADE, outline=MINT, width=3)
            for i in (1, 2):
                px = a + (b - a) * i / 3
                draw.line((px, y - 22, px, y + 20), fill=MINT, width=2)
        draw.rounded_rectangle((x - 32, y - 31, x + 32, y + 31), radius=8, fill=GOLD)
        draw.line((x, y - 31, x + 16, y - 57), fill=PAPER, width=4)


def scene_for_drawing(scene):
    name = scene.get("prop", "label")
    if name == "label":
        label = " ".join(scene.get("label", "").casefold().strip(" .!?").split())
        aliases = {"lunar module": "lander", "lunar roving vehicle": "rover"}
        noun = label.split()[-1] if label else ""
        name = aliases.get(label, noun if noun in PROPS else "label")
    text = scene.get("narration", "").casefold().replace("-", " ")
    stereo = any(
        cue in text
        for cue in (
            "red and blue glasses",
            "red blue glasses",
            "red and cyan glasses",
            "red cyan glasses",
        )
    )
    return {**scene, "prop": name, "anaglyph": stereo}


def draw_anaglyph(image, name, t, progress):
    """Draw two horizontally displaced views for red-left, cyan-right glasses."""
    box = (140, 248, 490, 522)
    subject = Image.new("RGB", (box[2], box[3]))
    prop(ImageDraw.Draw(subject), name, t, progress)
    subject = subject.crop(box).convert("L")
    backdrop = Image.new("L", subject.size)
    if name == "rover":
        ImageDraw.Draw(backdrop).line(
            (
                (12, 185),
                (62, 145),
                (96, 159),
                (155, 116),
                (210, 150),
                (257, 128),
                (338, 174),
            ),
            fill=116,
            width=3,
        )

    def eye(offset):
        return ImageChops.lighter(
            ImageChops.offset(subject, 4 * offset, 0),
            ImageChops.offset(backdrop, -offset, 0),
        )

    left, right = eye(1), eye(-1)
    stereo = Image.merge("RGB", (left, right, right))
    image.paste(ImageChops.screen(image.crop(box), stereo), box)


def frame(background, scene, t, progress, caption):
    im = background.copy()
    d = ImageDraw.Draw(im)
    diagram = scene.get("graphic")
    if diagram == "crescent":
        moon(d, 332, 394, 104, 0.15)
        d.arc(
            (210, 272, 454, 516),
            -90,
            -90 + max(1, int(355 * progress)),
            fill=GOLD,
            width=3,
        )
    elif diagram == "light":
        d.ellipse((65, 336, 139, 410), fill=GOLD)
        for n in (-1, 0, 1):
            x = int(146 + (t * 28) % 32)
            d.line((x, 371 + n * 23, 268, 371 + n * 23), fill=GOLD, width=3)
        d.ellipse((287, 294, 453, 460), fill=SHADE, outline=MUTED, width=2)
        d.pieslice((287, 294, 453, 460), 90, 270, fill=PAPER)
    elif diagram == "phases":
        for x, light in ((118, 0.13), (272, 0.5), (425, 1.0)):
            moon(d, x, 386, 54, light)
        x = 110 + int(315 * progress)
        d.line((110, 467, 427, 467), fill=SHADE, width=3)
        d.ellipse((x - 6, 461, x + 6, 473), fill=GOLD)
    elif diagram == "experiment":
        d.ellipse((421, 304, 469, 352), fill=GOLD)
        d.line((445, 353, 445, 393, 421, 393, 467, 393), fill=GOLD, width=4)
        d.ellipse((156, 318, 341, 444), outline=SHADE, width=2)
        a = progress * 2 * math.pi
        moon(
            d,
            int(248 + 92 * math.cos(a)),
            int(381 + 62 * math.sin(a)),
            33,
            (1 - math.cos(a)) / 2,
        )
    elif scene.get("anaglyph") and scene.get("prop", "label") != "label":
        draw_anaglyph(im, scene["prop"], t, progress)
    elif scene.get("prop", "label") != "label":
        prop(d, scene["prop"], t, progress)
    else:
        # A movable word card lets the presenter introduce any subject in the feed.
        x = 299 + int(16 * math.sin(t * 1.5))
        d.rounded_rectangle(
            (x - 120, 310, x + 120, 455), radius=24, outline=MINT, width=3
        )
        face = font(25, True)
        lines = wrap(scene["label"], face, 200)
        d.multiline_text(
            (x, 380),
            "\n".join(lines),
            font=face,
            fill=PAPER,
            anchor="mm",
            align="center",
        )
    stick(d, 107, 548, scene["action"], t)
    size = 31
    while size > 16:
        face = font(size, True)
        lines = wrap(caption, face, 416)
        if len(lines) <= 3 and all(face.getlength(line) <= 416 for line in lines):
            break
        size -= 1
    d.multiline_text(
        (270, 797),
        "\n".join(lines),
        font=face,
        fill=INK,
        anchor="mm",
        align="center",
        spacing=6,
    )
    return im
