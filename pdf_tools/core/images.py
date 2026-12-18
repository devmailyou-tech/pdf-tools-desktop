"""Images importées dans un PDF : format, orientation des photos, transparence, poids."""
from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

from .pdfio import check_image_size
from .tool import ToolError
from ..i18n import tr

_ORIENTATION = 0x0112  # balise EXIF : sens dans lequel l'appareil photo était tenu


@dataclass(frozen=True)
class PreparedImage:
    data: bytes        # JPEG ou PNG, prêt à être incorporé
    width: int
    height: int
    dpi: float = 96.0

    @property
    def ratio(self) -> float:
        return self.height / self.width


def load_images(path: Path | str, *, opacity: float = 1.0, all_frames: bool = False) -> list[PreparedImage]:
    """Image prête à incorporer (une par page pour un TIFF multipage avec `all_frames`).

    Un JPEG droit est repris tel quel : ni perte de qualité, ni fichier qui gonfle.
    """
    from PIL import Image, ImageSequence

    path = Path(path)
    check_image_size(path)
    try:
        with Image.open(path) as im:
            if (im.format == "JPEG" and im.mode in ("RGB", "L") and opacity >= 1
                    and im.getexif().get(_ORIENTATION, 1) == 1):
                im.load()  # un fichier tronqué doit être signalé maintenant
                return [PreparedImage(path.read_bytes(), im.width, im.height, _dpi(im))]
            frames = ImageSequence.Iterator(im) if all_frames and im.format == "TIFF" else [im]
            return [_encode(frame, opacity, jpeg=im.format in ("JPEG", "MPO")) for frame in frames]
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(tr("Image illisible : {name} ({exc})", name=path.name, exc=exc)) from exc


def load_image(path: Path | str, *, opacity: float = 1.0) -> PreparedImage:
    return load_images(path, opacity=opacity)[0]


def _dpi(im) -> float:
    try:
        value = float(im.info.get("dpi", (96,))[0])
    except (TypeError, ValueError, IndexError, ZeroDivisionError):
        return 96.0
    return value if 30 <= value <= 2400 else 96.0


def _encode(frame, opacity: float, jpeg: bool) -> PreparedImage:
    from PIL import ImageOps

    dpi = _dpi(frame)
    im = ImageOps.exif_transpose(frame)
    if im.mode.startswith(("I", "F")):  # 16 bits par point (scanners, imagerie) : ramené à 8 bits
        high = im.getextrema()[1]
        scale = 255 / max(65535 if "16" in im.mode else high, 1)
        im = im.convert("F").point(lambda v: v * scale + 0).convert("L")
    elif im.mode in ("P", "PA", "LA", "La", "RGBa") or "transparency" in im.info:
        im = im.convert("RGBA")
    elif im.mode not in ("1", "L", "RGB", "RGBA"):
        im = im.convert("RGB")  # CMJN, YCbCr, Lab…
    if opacity < 1:
        im = im.convert("RGBA")
        im.putalpha(im.getchannel("A").point(lambda a: round(a * opacity)))
    buffer = io.BytesIO()
    if jpeg and im.mode in ("RGB", "L"):
        im.save(buffer, "JPEG", quality=93, subsampling=0)
    else:
        im.save(buffer, "PNG")
    return PreparedImage(buffer.getvalue(), im.width, im.height, dpi)
