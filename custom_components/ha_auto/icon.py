"""App-Icon der HA-Auto-App als PNG zeichnen (Pillow), passend zu www/logo.svg."""
from __future__ import annotations

import io


def _bezier(p0, p1, p2, p3, n=24):
    pts = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        pts.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                    u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return pts


def _bogen(mx, my, r, n=24):
    """Radkasten: Halbkreis oben von rechts nach links."""
    import math  # noqa: PLC0415
    return [(mx + r * math.cos(math.pi * i / n), my - r * math.sin(math.pi * i / n)) for i in range(1, n + 1)]


def _mix(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


# App-Symbol: weißes Haus mit Auto auf Hellblau
BLAU = (0x1b, 0xbc, 0xf1)


def _ha_auto(groesse: int) -> bytes:
    """Logo „HA Auto“: weißes Haus mit Ladeblitz und Auto auf hellblauem Grund (randlos, für maskierbare Symbole)."""
    from PIL import Image, ImageDraw  # noqa: PLC0415

    f = 4
    w = groesse * f
    bild = Image.new("RGB", (w, w), BLAU)
    d = ImageDraw.Draw(bild)
    # Motiv im 100er-Raster; mittig auf 78 % verkleinert, damit es in runde Masken passt
    k = w / 100 * 0.78
    ox = oy = (w - 100 * k) / 2
    p = lambda x, y: (ox + x * k, oy + (y - 2) * k)  # noqa: E731
    weiss = (255, 255, 255)
    haus = [p(18, 50), p(50, 22), p(82, 50), p(82, 82), p(18, 82)]
    d.polygon(haus, fill=weiss)
    d.line(haus + [haus[0]], fill=weiss, width=round(4 * k), joint="curve")
    for x, y in haus:
        r = 2 * k
        d.ellipse([x - r, y - r, x + r, y + r], fill=weiss)
    d.polygon([p(52, 31), p(45, 43), p(51, 43), p(48, 52), p(56, 39), p(50, 39)], fill=BLAU)
    auto = [p(29, 70), p(32, 61)]
    auto += [p(*q) for q in _bezier((32, 61), (33.3, 58.3), (35.3, 57), (38, 57), 8)]
    auto.append(p(62, 57))
    auto += [p(*q) for q in _bezier((62, 57), (64.7, 57), (66.7, 58.3), (68, 61), 8)]
    auto += [p(71, 70), p(74, 72), p(74, 75), p(26, 75), p(26, 72)]
    d.polygon(auto, fill=BLAU)
    d.rounded_rectangle([p(37, 60), p(63, 68)], radius=2 * k, fill=weiss)
    for mx in (37, 63):
        x, y = p(mx, 76)
        d.ellipse([x - 6.25 * k, y - 6.25 * k, x + 6.25 * k, y + 6.25 * k], fill=weiss)
        d.ellipse([x - 5 * k, y - 5 * k, x + 5 * k, y + 5 * k], fill=BLAU)
        d.ellipse([x - 3.75 * k, y - 3.75 * k, x + 3.75 * k, y + 3.75 * k], fill=BLAU)
    puffer = io.BytesIO()
    bild.resize((groesse, groesse), Image.LANCZOS).save(puffer, "PNG", optimize=True)
    return puffer.getvalue()

def zeichnen(groesse: int) -> bytes:
    return _ha_auto(groesse)


def brand_anlegen(ordner: str) -> list[str]:
    """Symbole für die Integrationsliste von HA (custom_components/<domain>/brand/, ab HA 2026.3) aus dem Logo erzeugen."""
    import os  # noqa: PLC0415

    from PIL import Image, ImageDraw  # noqa: PLC0415

    os.makedirs(ordner, exist_ok=True)
    neu = []
    for name, groesse in (("icon.png", 256), ("icon@2x.png", 512), ("logo.png", 256), ("logo@2x.png", 512)):
        pfad = os.path.join(ordner, name)
        if os.path.isfile(pfad):
            continue
        bild = Image.open(io.BytesIO(_ha_auto(groesse))).convert("RGBA")
        f = 4
        maske = Image.new("L", (groesse * f, groesse * f), 0)
        ImageDraw.Draw(maske).rounded_rectangle([0, 0, groesse * f - 1, groesse * f - 1], radius=round(groesse * f * 0.22), fill=255)
        bild.putalpha(maske.resize((groesse, groesse), Image.LANCZOS))
        bild.save(pfad, "PNG", optimize=True)
        neu.append(name)
    return neu
