"""Phone photos: iPhone HEIC files, and pictures stored sideways with a note saying how to turn them."""
import io

from gifcooler_helper_scripts.convert import CleanError

ORIENTATION_TAG = 0x0112
HEIF_TYPES = {".heic", ".heif"}
HEIF_BRANDS = {b"heic", b"heix", b"heim", b"heis", b"mif1", b"msf1"}


def is_heif(body):
    return body[4:8] == b"ftyp" and body[8:12] in HEIF_BRANDS


def from_heif(body):
    """ffmpeg and the browser cannot be relied on to open HEIC, so a JPG (or PNG if see-through) is made."""
    try:
        from PIL import Image, ImageOps
        from pillow_heif import register_heif_opener
    except ImportError:
        raise CleanError("a part needed for iPhone HEIC photos is missing. Run install_click_here_setup.bat again")
    try:
        register_heif_opener()
        image = Image.open(io.BytesIO(body))
        picture = ImageOps.exif_transpose(image)
        out = io.BytesIO()
        if picture.mode in ("RGBA", "LA"):
            suffix = ".png"
            picture.save(out, format="PNG", icc_profile=image.info.get("icc_profile"))
        else:
            suffix = ".jpg"
            picture.convert("RGB").save(out, format="JPEG", quality=95, icc_profile=image.info.get("icc_profile"))
    except Exception:
        raise CleanError("could not read this HEIC photo. Save or share it as a JPG and try again")
    return out.getvalue(), suffix


def upright(body):
    """The picture turned the right way up, so the editor and ffmpeg agree on its shape."""
    from PIL import Image, ImageOps
    try:
        image = Image.open(io.BytesIO(body))
        if image.getexif().get(ORIENTATION_TAG, 1) == 1:
            return body
        kind = image.format
        turned = ImageOps.exif_transpose(image)
        out = io.BytesIO()
        turned.save(out, format=kind, quality=95, icc_profile=image.info.get("icc_profile"))
        return out.getvalue()
    except Exception:
        return body
