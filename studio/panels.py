"""Compose original documentary illustrations from reusable scenery, people and objects."""

import hashlib
import math
import random
import re

from PIL import Image, ImageDraw, ImageFont

INK = "#172e35"
GOLD = "#e8a349"
PAPER = "#f5e6c7"


class Pen:
    def __init__(self, draw, x=0, y=0, scale=1):
        self.draw, self.x, self.y, self.s = draw, x, y, scale

    def at(self, x, y, scale=1):
        return Pen(self.draw, self.x + self.s * x, self.y + self.s * y, self.s * scale)

    def pts(self, coords):
        return [
            (round(self.x + x * self.s), round(self.y + y * self.s)) for x, y in coords
        ]

    def line(self, coords, color=INK, width=3):
        self.draw.line(
            self.pts(coords),
            fill=color,
            width=max(1, round(width * self.s)),
            joint="curve",
        )

    def poly(self, coords, fill, edge=INK, width=3):
        self.draw.polygon(self.pts(coords), fill=fill)
        if edge:
            self.line([*coords, coords[0]], edge, width)

    def box(self, x, y, w, h, fill, edge=None, width=2):
        self.draw.rectangle(
            self.pts([(x, y), (x + w, y + h)]),
            fill,
            edge,
            max(1, round(width * self.s)),
        )

    def oval(self, x, y, w, h, fill, edge=None, width=2):
        self.draw.ellipse(
            self.pts([(x, y), (x + w, y + h)]),
            fill,
            edge,
            max(1, round(width * self.s)),
        )

    def text(self, xy, value, size, color=INK, anchor="lm"):
        size = max(10, round(size * self.s))
        try:
            font = ImageFont.truetype("DejaVuSans-Bold.ttf", size)
        except OSError:
            font = ImageFont.load_default(size=size)
        self.draw.text(self.pts([xy])[0], value, font=font, fill=color, anchor=anchor)


def earth(p, radius):
    g = p.at(0, 0, radius / 50)
    g.oval(-50, -50, 100, 100, "#90c9cb", INK, 2)
    g.poly(
        [
            (-46, -16),
            (-36, -30),
            (-24, -34),
            (-18, -24),
            (-1, -23),
            (0, -14),
            (-12, -6),
            (-9, 5),
            (-19, 7),
            (-25, -4),
            (-41, -4),
        ],
        "#d9cb8a",
        None,
    )
    g.poly(
        [(-8, 1), (6, 4), (12, 15), (3, 30), (-6, 41), (-10, 24), (-17, 13)],
        "#b4b582",
        None,
    )
    g.poly(
        [
            (13, -35),
            (31, -29),
            (42, -13),
            (31, -7),
            (20, -12),
            (18, -2),
            (10, -8),
            (7, -21),
        ],
        "#d7cf9d",
        None,
    )
    g.line([(-35, -24), (-19, -29), (1, -28)], "#e4f1da", 3)
    g.line([(5, 22), (20, 17), (33, 18)], "#e4f1da", 3)


def moon(p, r):
    g = p.at(0, 0, r / 50)
    g.oval(-50, -50, 100, 100, "#d8d9ca", INK, 2)
    for x, y, w in [
        (-25, -26, 17),
        (14, -15, 12),
        (-10, 2, 22),
        (20, 20, 9),
        (-20, 25, 11),
    ]:
        g.oval(x, y, w, w * 0.64, "#adb7af")
        g.line([(x + 2, y + 2), (x + w * 0.5, y)], "#e9ecdb", 1.5)


def backdrop(p, w, h, rng, space=False, ground=True):
    if space:
        colors = ("#13263d", "#425e71")
        mountain = ("#78919a", "#9daaa6", "#b9bbb0")
    else:
        colors = ("#77adb7", "#f6d5a0")
        mountain = ("#80a29d", "#698d83", "#c8ad75")
    c1 = bytes.fromhex(colors[0][1:])
    c2 = bytes.fromhex(colors[1][1:])
    bands = 64
    for i in range(bands):
        c = tuple(round(a + (b - a) * i / (bands - 1)) for a, b in zip(c1, c2))
        p.box(0, h * i / bands, w, h / bands + 1, c)
    if space:
        for _ in range(round(w * h / 4000)):
            x, y = rng.uniform(0, w), rng.uniform(0, h * (0.68 if ground else 1))
            r = rng.choice([0.7, 0.9, 1.4])
            p.oval(x, y, r * 2, r * 2, "#dae4d9")
    else:
        p.oval(w * 0.7, h * 0.14, h * 0.16, h * 0.16, "#ffe2a3")
    if not ground:
        return
    for j, col in enumerate(mountain):
        baseline = h * (0.55 + j * 0.085)
        amp = h * (0.11 - j * 0.027)
        step = w / 14
        points = [(i * step, baseline - rng.uniform(0, amp)) for i in range(15)]
        p.poly([*points, (w, h), (0, h)], col, None)
    for i in range(42):
        x = rng.uniform(0, w)
        y = rng.uniform(h * 0.74, h)
        a = (y / h - 0.65) * rng.uniform(24, 130)
        p.oval(x, y, a, max(1, a * 0.13), "#959f98" if space else "#ac945e")
        if i % 3 == 0:
            p.line(
                [(x + 1, y), (x + a * 0.5, y - 1)],
                "#d7d4bf" if space else "#e2c990",
                1.4,
            )


def rover(p):
    for x in [-74, 57]:
        p.oval(x - 15, -37, 46, 49, "#46545c", INK, 4)
        p.oval(x - 4, -28, 26, 31, "#9ca6a5", INK, 3)
    p.poly([(-98, -47), (54, -62), (99, -48), (82, -27), (-90, -22)], "#cba05d", INK, 4)
    p.poly(
        [(-98, -47), (-67, -58), (55, -63), (99, -48), (66, -43), (-79, -34)],
        "#eac575",
        INK,
        3,
    )
    for x in [-69, 60]:
        p.oval(x - 24, -38, 48, 49, "#3d4f55", INK, 4)
        p.oval(x - 12, -27, 25, 26, "#9ba49d", INK, 3)
        for a in range(0, 360, 45):
            dx, dy = math.cos(math.radians(a)), math.sin(math.radians(a))
            p.line(
                [(x + dx * 15, -14 + dy * 17), (x + dx * 19, -14 + dy * 20)],
                "#b7c0b4",
                1.5,
            )
    for x in [-46, -11]:
        p.poly(
            [
                (x, -50),
                (x - 7, -84),
                (x + 4, -91),
                (x + 11, -63),
                (x + 30, -64),
                (x + 28, -54),
            ],
            "#d3d9cc",
            INK,
            3,
        )
    p.line([(37, -63), (47, -115), (55, -136)], INK, 4)
    p.poly(
        [(29, -149), (42, -145), (59, -132), (70, -116), (53, -119), (39, -129)],
        "#e1cfaa",
        INK,
        3,
    )
    p.line([(30, -149), (69, -117), (60, -146), (45, -141)], INK, 1.8)
    p.line([(-73, -49), (-78, -102)], INK, 5)
    p.box(-92, -112, 26, 16, "#c4c6af", INK, 3)
    p.box(-98, -110, 9, 10, "#57747a", INK)
    p.line([(81, -51), (89, -155)], INK, 2)


def lander(p, ascent=False):
    if not ascent:
        for sign in [-1, 1]:
            p.line([(sign * 32, -66), (sign * 77, -6), (sign * 24, -42)], "#262f32", 5)
            p.line([(sign * 32, -66), (sign * 77, -6)], "#d8bc75", 2)
            p.oval(sign * 77 - 12, -6, 24, 6, "#dfc58a", INK)
        p.poly(
            [(-44, -69), (-23, -83), (35, -81), (52, -63), (46, -33), (-42, -33)],
            "#b97b37",
            INK,
            4,
        )
        p.poly([(-45, -69), (-12, -77), (17, -69), (12, -34), (-40, -34)], "#e2ae4f")
        for x in [-30, -5, 21]:
            p.line([(x, -68), (x + 7, -54), (x, -36)], "#f3cf76", 2)
    else:
        p.poly([(-15, -37), (0, 1), (15, -37)], "#eea84a", None)
        p.poly([(-7, -39), (0, -13), (7, -39)], "#ffe0a1", None)
    p.poly(
        [
            (-42, -82),
            (-48, -115),
            (-25, -133),
            (24, -135),
            (40, -117),
            (52, -105),
            (42, -80),
            (22, -67),
            (-20, -67),
        ],
        "#cdd4cd",
        INK,
        4,
    )
    p.poly(
        [(-44, -112), (-27, -128), (-10, -125), (-15, -105), (-33, -100)],
        "#55777c",
        INK,
        3,
    )
    p.poly([(4, -128), (25, -129), (35, -116), (10, -106)], "#274954", INK, 3)
    p.poly([(-16, -101), (14, -99), (18, -79), (-17, -78)], "#b4bdb1", INK, 2)
    p.line([(-33, -130), (-44, -158), (-54, -160)], INK, 2)
    p.line([(29, -133), (41, -154)], INK, 2)
    p.oval(33, -159, 20, 6, "#e4dac2", INK)
    p.box(-43, -94, 11, 14, GOLD, INK, 1.6)
    if ascent:
        p.poly(
            [(-24, -68), (22, -68), (13, -51), (17, -40), (-17, -40), (-12, -52)],
            "#657477",
            INK,
            3,
        )


def orbiter(p):
    p.poly(
        [
            (-80, -15),
            (-54, -28),
            (23, -28),
            (45, -15),
            (45, 17),
            (20, 29),
            (-54, 25),
            (-80, 12),
        ],
        "#a8b7ba",
        INK,
        3,
    )
    p.poly([(23, -28), (83, 0), (20, 29), (31, 12)], "#dedfd2", INK, 3)
    p.poly([(-80, -9), (-100, -17), (-100, 16), (-79, 9)], "#627579", INK, 3)
    for x in [-52, -37, -21]:
        p.line([(x, -24), (x, 23)], "#708a8b", 2)
    p.poly([(34, -13), (45, -9), (42, -3), (32, -7)], "#334e5a")


def person(p, modern=False, headset=False, clothes="#427e7b", skin="#c58a61"):
    # Three-quarter profile, two-piece clothing, and a hand angled toward the scene.
    p.poly([(-21, -62), (-1, -61), (-3, -11), (-8, -4), (-21, -5)], "#354f59", INK, 3)
    p.poly([(-2, -63), (19, -62), (24, -13), (17, -7), (5, -10)], "#4e6267", INK, 3)
    p.poly([(-20, -9), (-6, -9), (-4, -2), (-27, 0), (-28, -4)], INK)
    p.poly([(10, -12), (21, -13), (33, -5), (31, 0), (10, -3)], INK)
    p.poly(
        [
            (-22, -130),
            (-7, -138),
            (13, -136),
            (30, -116),
            (17, -91),
            (22, -61),
            (-23, -60),
            (-29, -92),
        ],
        clothes,
        INK,
        4,
    )
    p.poly([(-6, -139), (10, -139), (14, -130), (5, -118), (-7, -128)], skin, INK, 2)
    p.poly(
        [(-23, -125), (-31, -118), (-37, -87), (-30, -76), (-23, -86), (-17, -112)],
        clothes,
        INK,
        3,
    )
    p.oval(-36, -86, 12, 20, skin, INK, 2)
    p.poly(
        [
            (19, -127),
            (30, -115),
            (35, -97),
            (50, -99),
            (53, -90),
            (30, -82),
            (15, -108),
        ],
        clothes,
        INK,
        3,
    )
    p.poly(
        [
            (47, -101),
            (58, -105),
            (64, -102),
            (58, -98),
            (63, -95),
            (54, -88),
            (46, -90),
        ],
        skin,
        INK,
        2,
    )
    p.oval(-24, -190, 56, 58, skin, INK, 3)
    p.poly(
        [
            (21, -175),
            (35, -159),
            (30, -156),
            (26, -156),
            (27, -148),
            (18, -141),
            (1, -138),
            (-10, -146),
            (-15, -155),
        ],
        skin,
        None,
    )
    p.line([(26, -169), (34, -159), (29, -156), (26, -156)], INK, 2.4)
    p.poly(
        [
            (-22, -159),
            (-27, -178),
            (-18, -194),
            (-6, -198),
            (6, -195),
            (15, -199),
            (30, -187),
            (31, -178),
            (22, -181),
            (11, -178),
            (2, -183),
            (-8, -175),
            (-13, -155),
        ],
        "#334247",
        INK,
        3,
    )
    p.oval(-17, -166, 11, 16, skin, INK, 2)
    p.line([(13, -171), (22, -171)], INK, 2.8)
    p.oval(19, -168, 4, 5, INK)
    p.line([(17, -149), (25, -149)], INK, 2)
    if modern:
        p.poly(
            [(-7, -136), (2, -123), (5, -116), (-6, -122), (-14, -133)], PAPER, INK, 1.8
        )
        p.line([(3, -122), (3, -74)], "#7a877c", 1.2)
        p.box(8, -113, 12, 9, PAPER, INK, 1.6)
    else:
        p.poly(
            [(-14, -132), (-5, -136), (21, -72), (17, -62), (9, -72)], GOLD, INK, 1.6
        )
    if headset:
        p.line([(-18, -166), (-18, -185), (-8, -195), (6, -197), (17, -192)], INK, 4)
        p.oval(-22, -171, 12, 22, "#50646b", INK, 3)
        p.line([(-15, -153), (0, -146), (16, -149)], INK, 2)


def crt(p, x, y, w, h):
    p.box(x, y, w, h, "#c0c1ab", INK, 3)
    p.box(x + 4, y + 4, w - 8, h - 10, "#304e53", INK, 1)
    p.line(
        [
            (x + 8, y + h * 0.54),
            (x + w * 0.32, y + h * 0.54),
            (x + w * 0.42, y + h * 0.34),
            (x + w * 0.55, y + h * 0.7),
            (x + w * 0.66, y + h * 0.5),
            (x + w - 8, y + h * 0.5),
        ],
        "#89bba4",
        1.5,
    )


def mission_control(p, w, h, portrait):
    p.box(0, 0, w, h, "#79918d")
    p.box(0, h * 0.065, w, h * 0.56, "#aeb8a7")
    p.box(w * 0.08, h * 0.14, w * 0.84, h * 0.37, "#495e63", INK, 4)
    screen = p.at(w * 0.12, h * 0.18)
    sw, sh = w * 0.76, h * 0.29
    screen.box(0, 0, sw, sh, "#284a52", INK)
    for i in range(1, 8):
        screen.line([(sw * i / 8, 0), (sw * i / 8, sh)], "#466369", 1)
    for j in range(1, 4):
        screen.line([(0, sh * j / 4), (sw, sh * j / 4)], "#466369", 1)
    points = [
        (sw * t / 18, sh * (0.85 - 0.65 * math.sin((t + 1) / 20 * math.pi)))
        for t in range(19)
    ]
    screen.line(points, "#e2b563", 3)
    screen.oval(points[12][0] - 4, points[12][1] - 4, 8, 8, GOLD)
    floor = h * 0.59
    p.box(0, floor, w, h - floor, "#586e6e")
    p.line([(0, floor), (w, floor)], INK, 4)
    for x in [-w * 0.09, w * 0.24, w * 0.6, w * 0.93]:
        crt(p, x, floor - h * 0.045, w * 0.18, h * 0.095)
    actor = p.at(
        w * (0.35 if portrait else 0.42), h * 0.97, min(w / 360, h / 270) * 0.87
    )
    person(actor, True, True, "#d9d6bc", "#bd886d")
    desk = p.at(w * 0.47, h * 0.77, min(w / 440, h / 290))
    desk.poly([(-6, 2), (120, -19), (178, -2), (155, 32), (5, 51)], "#62837d", INK, 4)
    desk.poly([(5, 51), (155, 32), (155, 69), (11, 87)], "#344f54", INK, 4)
    crt(desk, 27, -31, 47, 31)
    crt(desk, 80, -39, 45, 32)
    for x in range(18, 122, 12):
        desk.box(x, 15 - (x // 15), 7, 3, GOLD)


def taj_mahal(p, w, h, unit):
    horizon = h * 0.70
    p.box(0, horizon, w, h - horizon, "#8aa37b")
    p.poly(
        [(w * 0.47, horizon), (w * 0.53, horizon), (w * 0.72, h), (w * 0.28, h)],
        "#d9c29e",
        None,
    )
    p.poly(
        [(w * 0.486, horizon), (w * 0.514, horizon), (w * 0.65, h), (w * 0.35, h)],
        "#7ea9ab",
        None,
    )
    for side in [-1, 1]:
        for j in range(7):
            z = (j + 1) / 8
            x = w * (0.5 + side * (0.06 + 0.32 * z))
            y = horizon + h * 0.25 * z
            height = h * (0.025 + 0.085 * z)
            p.oval(
                x - height * 0.14, y - height, height * 0.28, height, "#436756", INK, 1
            )
    a = p.at(w * 0.5, horizon, unit * (1.0 if w < h else 1.12))
    ivory = "#f6e9ce"
    stone = "#c2b597"
    a.box(-171, -11, 342, 11, stone, INK, 2.5)
    for x in [-157, -105, 105, 157]:
        ht = 103 if abs(x) == 105 else 124
        a.poly([(x - 6, -12), (x - 3, -ht), (x + 3, -ht), (x + 6, -12)], ivory, INK, 2)
        for k in [0.40, 0.72, 0.93]:
            a.box(x - 6, -ht * k, 12, 3, stone, INK, 1)
        a.box(x - 5, -ht - 9, 10, 9, ivory, INK, 1.5)
        a.poly([(x - 8, -ht - 10), (x, -ht - 20), (x + 8, -ht - 10)], ivory, INK, 1.5)
    a.box(-89, -79, 178, 67, ivory, INK, 3)
    a.box(-33, -93, 66, 81, "#f8eedb", INK, 3)
    a.box(-35, -108, 70, 15, stone, INK, 2)
    for x in [-66, 66]:
        a.box(x - 12, -94, 24, 15, ivory, INK, 2)
        a.poly(
            [(x - 15, -96), (x - 12, -102), (x, -111), (x + 12, -102), (x + 15, -96)],
            ivory,
            INK,
            2,
        )
    side = [
        (0, -170),
        (10, -161),
        (25, -152),
        (35, -140),
        (39, -128),
        (38, -118),
        (31, -107),
    ]
    a.poly([*side, *[(-x, y) for x, y in reversed(side[1:])]], ivory, INK, 3)
    a.line([(0, -180), (0, -168)], INK, 2)
    a.line([(0, -166), (14, -152), (24, -133), (23, -113)], stone, 2)

    def arch(x, y, wide, high):
        a.poly(
            [
                (x - wide, y),
                (x - wide, y - high * 0.55),
                (x - wide * 0.72, y - high * 0.78),
                (x, y - high),
                (x + wide * 0.72, y - high * 0.78),
                (x + wide, y - high * 0.55),
                (x + wide, y),
            ],
            "#7c8279",
            INK,
            1.5,
        )

    arch(0, -12, 22, 63)
    for x in [-74, -51, 51, 74]:
        arch(x, -17, 7, 17)
        arch(x, -45, 7, 17)
    a.line([(-88, -76), (88, -76)], stone, 1.4)


def temple(p):
    p.poly([(-126, 0), (-126, -15), (128, -15), (136, 0)], "#9d754d", INK, 3)
    p.box(-108, -51, 216, 35, "#d8b578", INK, 3)
    for x in range(-94, 100, 24):
        p.box(x, -50, 7, 30, "#957149", INK, 1.2)
    for level in range(5):
        y = -52 - level * 23
        half = 99 - level * 14
        p.poly(
            [(-half, y), (half, y), (half - 7, y - 24), (-half + 7, y - 24)],
            "#ddbe85",
            INK,
            2.7,
        )
        for x in range(-half + 12, half - 7, 20):
            p.oval(x, y - 18, 7, 12, "#a48059", INK, 1)
        p.poly(
            [(-half - 6, y), (-half - 7, y - 6), (half + 7, y - 6), (half + 6, y)],
            "#a88256",
            INK,
            1.8,
        )
    p.poly(
        [(-41, -167), (-34, -181), (-14, -188), (15, -188), (36, -181), (42, -167)],
        "#cfab71",
        INK,
        3,
    )
    for x in [-27, -13, 0, 13, 27]:
        p.oval(x - 2, -193, 4, 8, GOLD, INK, 1)
    p.poly(
        [(-17, -15), (-17, -34), (-12, -44), (0, -50), (12, -44), (17, -34), (17, -15)],
        "#504e42",
        INK,
        2,
    )


def column(p):
    p.poly([(-27, 0), (30, 0), (26, -10), (-24, -10)], "#bc9a6d", INK, 3)
    p.poly([(-20, -10), (-16, -114), (17, -114), (21, -10)], "#d7bc8c", INK, 3)
    for x in [-9, 0, 9]:
        p.line([(x, -107), (x, -16)], "#ac916e", 2)
    p.box(-26, -122, 53, 10, "#b49b73", INK)
    p.box(-32, -132, 65, 11, "#dec99d", INK)


def sailboat(p):
    p.poly(
        [
            (-103, -24),
            (-73, -16),
            (60, -15),
            (104, -38),
            (84, -7),
            (56, 2),
            (-63, 2),
            (-85, -5),
        ],
        "#965f42",
        INK,
        4,
    )
    p.line([(-82, -13), (57, -7), (86, -21)], GOLD, 2)
    p.line([(-4, -18), (-4, -155)], INK, 5)
    p.poly([(-10, -145), (-67, -40), (-10, -44)], "#ecd09a", INK, 3)
    p.poly([(3, -147), (56, -114), (69, -47), (2, -40), (16, -90)], "#f3dcaa", INK, 3)
    p.line([(-2, -148), (83, -22)], INK, 1.5)
    p.poly([(-4, -155), (23, -149), (-4, -143)], "#ae5944", INK, 1.5)


def market(p):
    p.line([(-91, 0), (-91, -131), (86, -131), (86, 0)], INK, 6)
    p.poly([(-88, -139), (82, -139), (106, -104), (-113, -104)], "#f0cc89", INK, 4)
    for x in [-78, -31, 16, 63]:
        p.poly(
            [(x, -137), (x + 18, -137), (x + 29, -105), (x + 5, -105)], "#b6674c", None
        )
    p.line([(-111, -104), (104, -104)], INK, 4)
    p.box(-94, -52, 190, 10, "#966744", INK)
    p.box(-83, -41, 165, 40, "#c39c65", INK, 3)
    for x in [-65, -34, 4, 38]:
        p.oval(x, -69, 26, 17, "#c89152", INK, 2)
        p.box(x + 6, -73, 13, 6, "#f1c381", INK, 1.5)


def archive_desk(p, w, h, index, terms):
    p.box(0, 0, w, h, "#d4b985")
    p.box(0, 0, w, h * 0.53, "#75908a")
    for x in range(25, round(w), 45):
        p.box(x, 0, 5, h * 0.53, "#68847d")
    a = p.at(w * 0.51, h * 0.69, min(w / 490, h / 380))
    a.oval(-180, -54, 360, 111, "#ac8d64")
    a.poly(
        [
            (-155, -112),
            (-51, -124),
            (2, -102),
            (61, -124),
            (153, -110),
            (165, 5),
            (40, 19),
            (0, 9),
            (-40, 20),
            (-168, 3),
        ],
        "#6b5a45",
        INK,
        4,
    )
    a.poly(
        [(-147, -117), (-63, -128), (0, -108), (0, 0), (-46, 10), (-159, -3)],
        "#f4e4b8",
        INK,
        3,
    )
    a.poly(
        [(0, -108), (62, -130), (145, -120), (158, -5), (47, 7), (0, 0)],
        "#ecd8a9",
        INK,
        3,
    )
    for j in range(5):
        a.line(
            [(-132, -91 + j * 16), (-66, -100 + j * 16), (-20, -87 + j * 16)],
            "#aa986c",
            1.5,
        )
        a.line(
            [(19, -89 + j * 16), (64, -101 + j * 16), (131, -99 + j * 16)],
            "#ab966c",
            1.5,
        )
    ax, ay = (57, -72) if index % 2 == 0 else (-57, -59)
    a.line([(ax + 26, ay + 29), (ax + 81, ay + 86)], INK, 13)
    a.line([(ax + 34, ay + 38), (ax + 77, ay + 82)], "#a46446", 7)
    a.oval(ax - 44, ay - 44, 88, 88, "#ead8a7", INK, 6)
    a.oval(ax - 38, ay - 38, 76, 76, None, "#af955c", 2)
    datum = next(
        (v for v in terms.split() if re.fullmatch(r"[0-9]{3,4}", v.strip(".,;:"))), None
    )
    if datum:
        a.text((ax, ay), datum.strip(".,;:"), 19, anchor="mm")
    else:
        for j in [-12, 0, 12]:
            a.line([(ax - 20, ay + j), (ax + 18, ay + j - 4)], "#7d8069", 2)


def scene_kind(scene, source, index):
    text = " ".join(
        scene.get(key, "") for key in ("narration", "picture", "heading")
    ).lower()
    setting = (source.get("title", "") + " " + source.get("visual_setting", "")).lower()
    if re.search(
        r"apollo|lunar module|moon landing|moon mission", text + " " + setting
    ):
        if re.search(r"signals?|light.time|time delay", text):
            return "signal"
        if re.search(r"mission control|in houston|fendell", text):
            return "control"
        if re.search(r"lunar orbit|command module|rendezvous", text):
            return "orbit"
        if re.search(r"rover|television camera", text):
            return "rover"
        if re.search(r"liftoff|lunar module|challenger|astronaut", text):
            return "lander"
    if re.search(
        r"harbou?r|sailed|sailing|sailboat|merchant ship|shipping|sea trade", text
    ):
        return "harbor"
    if re.search(r"bazaar|marketplace|merchants?|market street|traded goods", text):
        return "market"
    if "taj mahal" in (text + " " + setting) and re.search(
        r"taj|agra|marble|mausoleum|dome|garden|minaret", text
    ):
        return "taj"
    south = bool(
        re.search(r"hampi|vijayanagara|tamil|dravidi|south india", setting + " " + text)
    )
    if south and re.search(r"temple|hampi|shrine|gopura|capital|sanctum", text):
        return "temple"
    if re.search(r"colonnade|pillar|columns|aqueduct|roman forum", text):
        return "colonnade"
    if re.search(r"river|irrigat|canal|reservoir|riverbank", text):
        return "river"
    if re.search(r"\b(?:1[0-9]{3}|20[0-9]{2})\b", text):
        return "date"
    return ("record", "exhibit", "record", "exhibit")[index % 4]


def render(scene, source, index, short, path):
    w, h = (540, 960) if short else (1000, 562.5)
    size = (720, 1280) if short else (1280, 720)
    oversample = 1.5
    image = Image.new("RGB", (round(size[0] * oversample), round(size[1] * oversample)))
    p = Pen(ImageDraw.Draw(image), scale=image.width / w)
    seed = int.from_bytes(
        hashlib.sha256(source.get("title", "").encode()).digest()[:8], "big"
    )
    rng = random.Random(seed)
    kind = scene_kind(scene, source, index)
    fact = scene.get("narration", "")
    baseline = h * 0.84
    unit = min(w / 540, h / 355)
    if kind in {"rover", "lander", "signal", "orbit"}:
        surface = kind in {"lander", "rover"}
        backdrop(p, w, h, rng, True, surface)
        if surface:
            earth(p.at(w * 0.76, h * 0.21), min(w, h) * 0.06)
            if kind == "rover":
                lander(p.at(w * 0.78, h * 0.64, unit * 0.54))
                rover(p.at(w * 0.41, baseline, unit * (1.15 if short else 1.35)))
            else:
                lander(p.at(w * 0.52, baseline, unit * 1.6))
                rover(p.at(w * 0.17, h * 0.7, unit * 0.35))
        elif kind == "orbit":
            moon(p.at(w * 0.54, h * 1.55), h * 0.88)
            orbiter(p.at(w * (0.67 if short else 0.73), h * 0.35, unit * 1.05))
            lander(p.at(w * 0.31, h * 0.72, unit * 1.28), True)
            for k in range(5):
                tx = w * (0.41 + k * 0.039)
                ty = h * (0.55 - k * 0.029)
                p.line([(tx, ty), (tx + w * 0.018, ty - h * 0.012)], "#bbd1bf", 2)
        else:
            x1, y1 = w * 0.25, h * 0.64
            x2, y2 = w * 0.77, h * 0.34
            for j in range(13):
                t = j / 13
                u = (j + 0.62) / 13
                p.line(
                    [
                        (x1 + (x2 - x1) * t, y1 + (y2 - y1) * t),
                        (x1 + (x2 - x1) * u, y1 + (y2 - y1) * u),
                    ],
                    GOLD,
                    3,
                )
            earth(p.at(x1, y1), min(w, h) * 0.17)
            moon(p.at(x2, y2), min(w, h) * 0.095)
            p.text((x1, y1 + min(w, h) * 0.22), "EARTH", 17, PAPER, "mm")
            p.text((x2, y2 + min(w, h) * 0.15), "MOON", 17, PAPER, "mm")
    elif kind == "control":
        mission_control(p, w, h, short)
    elif kind in {"market", "temple", "taj", "colonnade", "river", "harbor"}:
        backdrop(p, w, h, rng)
        if kind in {"harbor", "river"}:
            p.poly(
                [(0, h * 0.61), (w * 0.4, h * 0.65), (w, h * 0.57), (w, h), (0, h)],
                "#68a0a0",
                None,
            )
            for _ in range(37):
                x, y = rng.uniform(0, w), rng.uniform(h * 0.66, h * 0.96)
                p.line([(x, y), (x + rng.uniform(8, 52), y - 2)], "#9bbdb0", 1.6)
            if kind == "harbor":
                sailboat(p.at(w * 0.49, h * 0.80, unit * 1.45))
            else:
                p.poly(
                    [
                        (0, h * 0.85),
                        (w * 0.32, h * 0.76),
                        (w * 0.55, h * 0.80),
                        (w * 0.70, h),
                        (0, h),
                    ],
                    "#c9b67c",
                    None,
                )
                for x in [w * 0.10, w * 0.17, w * 0.26]:
                    for k in [-1, 0, 1]:
                        p.line(
                            [(x, h * 0.86), (x + k * 8, h * 0.80 - abs(k) * 5)],
                            "#68866c",
                            3,
                        )
                person(p.at(w * 0.31, h * 0.88, unit * 0.79), clothes="#a9674b")
        elif kind == "market":
            market(p.at(w * 0.62, baseline, unit * 1.16))
            person(p.at(w * 0.25, baseline + 3, unit * 0.94))
        elif kind == "taj":
            taj_mahal(p, w, h, unit)
        elif kind == "temple":
            temple(p.at(w * 0.60, baseline, unit * 1.35))
            person(p.at(w * 0.21, baseline + 8, unit * 0.69), clothes="#ac644c")
        else:
            for j in range(5):
                x = w * (0.79 - j * 0.13)
                a = p.at(x, baseline - j * 2, unit * (0.8 + j * 0.13))
                column(a)
            person(p.at(w * 0.73, baseline + 15, unit * 0.77), clothes="#a9634b")
    elif kind == "exhibit":
        backdrop(p, w, h, rng, False, False)
        p.box(0, h * 0.60, w, h * 0.4, "#ac916c")
        a = p.at(w * 0.51, h * 0.62, unit * 1.35)
        a.box(-119, -109, 231, 139, "#7b6450", INK, 4)
        a.box(-111, -102, 215, 125, "#eedbb0", INK, 2)
        a.box(-12, 30, 12, 50, "#796d51", INK)
        a.box(-61, 76, 106, 7, "#867554", INK)
        words = scene.get("heading", "").split()
        lines = []
        line = ""
        for word in words[:8]:
            if line and len(line) + len(word) > 21:
                lines.append(line)
                line = ""
            line = (line + " " + word).strip()
        if line:
            lines.append(line)
        for i, line in enumerate(lines[:3]):
            a.text(
                (0, -45 + (i - (min(len(lines), 3) - 1) / 2) * 18),
                line,
                12,
                anchor="mm",
            )
        a.line([(-50, -78), (50, -78)], "#b09458", 2)
        a.line([(-31, 0), (31, 0)], "#b09458", 2)
        person(p.at(w * 0.19, h * 0.84, unit * 0.68), True, clothes="#b2b7a0")
    else:
        archive_desk(p, w, h, index, fact)
    # Hold one composition for the entire take, varying the framing between beats.
    zoom = (1.0, 1.06, 1.13, 1.035)[index % 4]
    if zoom > 1:
        iw, ih = image.size
        cw, ch = round(iw / zoom), round(ih / zoom)
        left = round((iw - cw) * (0.38 if index % 2 else 0.62))
        top = round((ih - ch) * 0.48)
        image = image.crop((left, top, left + cw, top + ch))
    image.resize(size, Image.Resampling.LANCZOS).save(path)


LABELS = {
    "taj": "Taj Mahal",
    "rover": "The rover camera",
    "lander": "The lunar module",
    "control": "Mission Control",
    "orbit": "Lunar orbit",
    "signal": "The signal delay",
    "market": "The marketplace",
    "temple": "Temple architecture",
    "colonnade": "The colonnade",
    "harbor": "At sea",
    "river": "The waterway",
}


def label(scene, source, index):
    kind = scene_kind(scene, source, index)
    heading = scene.get("heading", "").strip()
    if (
        len(heading) < 43
        and 1 <= len(heading.split()) <= 6
        and heading.casefold() not in {"scene", "shot"}
    ):
        return heading
    return LABELS.get(kind, "")
