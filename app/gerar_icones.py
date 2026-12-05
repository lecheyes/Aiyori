"""Gera os ícones do Aiyori (onda japonesa, paleta Nord) a partir de assets/nova_logo.png (Pillow + numpy).

Da arte original só a onda é aproveitada (recortada por cor, sem o texto); o selo, o disco e o arco são redesenhados
nas cores Nord exatas. Tamanhos pequenos usam um desenho simplificado, com a onda maior, para continuar legível.

Saídas:
  app/icone.ico                         16, 32, 48, 64, 128, 256 (executável + barra de título)
  app/logo.png                          256 px (sidebar do app)
  extension/icons/icon{16,32,48,128}.png  cantos externos transparentes
Uso: python app/gerar_icones.py
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

APP = Path(__file__).resolve().parent
ROOT = APP.parent
SRC = ROOT / "assets" / "nova_logo.png"

BASE = (0x2E, 0x34, 0x40)     # Polar Night
SURFACE = (0x3B, 0x42, 0x52)
BORDER = (0x4C, 0x56, 0x6A)
ICE = (0x88, 0xC0, 0xD0)      # Frost
SNOW = (0xEC, 0xEF, 0xF4)     # Snow Storm

CANVAS = 1024
SS = 2  # superamostragem do selo (bordas lisas)


def _ramp(rgb: np.ndarray, start: np.ndarray, end: np.ndarray, low: float, high: float) -> np.ndarray:
    """Quanto cada pixel avançou da cor `start` para a cor `end` (0..1), com transição curta entre low e high."""
    axis = end - start
    t = ((rgb - start) @ axis) / float(axis @ axis)
    return np.clip((t - low) / (high - low), 0.0, 1.0)


def wave() -> Image.Image:
    """A onda da arte original, recolorida: azul-gelo com a espuma em branco-neve, fundo transparente."""
    art = Image.open(SRC).convert("RGB")
    rgb = np.asarray(art, dtype=np.float64)
    dark = np.median(rgb[300:340, 150:190].reshape(-1, 3), axis=0)     # fundo
    blue = np.median(rgb[640:660, 490:520].reshape(-1, 3), axis=0)     # corpo da onda
    white = np.median(rgb[295:305, 505:520].reshape(-1, 3), axis=0)    # espuma
    alpha = _ramp(rgb, dark, blue, 0.40, 0.72)
    foam = _ramp(rgb, blue, white, 0.30, 0.70)
    # só o miolo: deixa de fora a moldura, o arco cinza e o nome escrito embaixo
    inside = Image.new("L", art.size, 0)
    ImageDraw.Draw(inside).ellipse((190, 232, 836, 826), fill=255)
    alpha *= np.asarray(inside, dtype=np.float64) / 255.0
    color = np.array(ICE) + foam[..., None] * (np.array(SNOW) - np.array(ICE))
    out = np.dstack([color, alpha * 255.0]).round().astype(np.uint8)
    image = Image.fromarray(out, "RGBA")
    box = image.getchannel("A").point(lambda a: 255 if a > 40 else 0).getbbox()
    cropped = image.crop(box)
    side = max(cropped.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(cropped, ((side - cropped.width) // 2, (side - cropped.height) // 2))
    return square


def simplified(mark: Image.Image, size: int = 33) -> Image.Image:
    """Para 16 px: fecha os sulcos finos (viram ruído) e preserva a curva grande e a espuma."""
    alpha = mark.getchannel("A").filter(ImageFilter.MaxFilter(size)).filter(ImageFilter.MinFilter(size))
    flat = Image.new("RGBA", mark.size, ICE + (255,))  # o que foi preenchido fica azul-gelo; a espuma permanece
    flat.alpha_composite(mark)
    flat.putalpha(alpha)
    return flat


def badge(mark: Image.Image, *, fill, scale: float, border: int = 0, radius: float = 0.225, disc: float = 0.0) -> Image.Image:
    """Selo quadrado arredondado (cantos externos transparentes) com a onda centralizada. Medidas em 1024 px."""
    size = CANVAS * SS
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((0, 0, size - 1, size - 1), radius=int(size * radius), fill=fill + (255,),
                           outline=BORDER + (255,) if border else None, width=border * SS)
    mid = size / 2
    if disc:
        r = size * disc / 2
        draw.ellipse((mid - r, mid - r, mid + r, mid + r), fill=BASE + (255,))
        arc = r + 6 * SS
        draw.arc((mid - arc, mid - arc, mid + arc, mid + arc), start=188, end=352, fill=BORDER + (255,), width=26 * SS)
    side = int(size * scale)
    w = mark.resize((side, side), Image.LANCZOS)
    img.alpha_composite(w, ((size - side) // 2, (size - side) // 2))
    return img.resize((CANVAS, CANVAS), Image.LANCZOS)


def icons() -> dict[int, Image.Image]:
    mark = wave()
    full = badge(mark, fill=SURFACE, scale=0.64, border=22, disc=0.76)
    medium = badge(mark, fill=SURFACE, scale=0.78, border=30)
    small = badge(mark, fill=SURFACE, scale=0.84, border=36)
    tiny = badge(simplified(mark), fill=BASE, scale=0.92, radius=0.2)
    variant = {16: tiny, 32: small, 48: medium, 64: medium, 128: full, 256: full}
    return {size: img.resize((size, size), Image.LANCZOS) for size, img in variant.items()}


def main() -> None:
    made = icons()
    sizes = sorted(made)
    made[256].save(APP / "icone.ico", format="ICO", sizes=[(s, s) for s in sizes],
                   append_images=[made[s] for s in sizes if s != 256])
    made[256].save(APP / "logo.png")
    folder = ROOT / "extension" / "icons"
    folder.mkdir(parents=True, exist_ok=True)
    for s in (16, 32, 48, 128):
        made[s].save(folder / f"icon{s}.png")
    print("Ícones gerados:", APP / "icone.ico", APP / "logo.png", folder)


if __name__ == "__main__":
    main()
