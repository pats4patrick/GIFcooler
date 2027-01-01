"""ffmpeg cannot read animated WebP, so it is turned into a GIF first."""
import io

from gifcooler_helper_scripts.convert import CleanError


def webp_is_animated(body):
    if body[:4] != b"RIFF" or body[8:12] != b"WEBP":
        return False
    # the extended header has an "animation" flag; a large colour profile can push ANIM far down the file
    if body[12:16] == b"VP8X" and len(body) > 20:
        return bool(body[20] & 0x02)
    return b"ANIM" in body[:256]


def webp_to_gif(body):
    try:
        from PIL import Image, ImageSequence
    except ImportError:
        raise CleanError("a part needed for animated WebP files is missing. Run install_click_here_setup.bat again")
    try:
        image = Image.open(io.BytesIO(body))
        frames, durations = [], []
        for frame in ImageSequence.Iterator(image):
            frames.append(frame.convert("RGBA"))
            durations.append(max(20, int(frame.info.get("duration", 100))))
        if len(frames) < 2:
            raise ValueError("only one frame")
        out = io.BytesIO()
        frames[0].save(out, format="GIF", save_all=True, append_images=frames[1:], duration=durations, loop=0, disposal=2, optimize=False)
    except Exception:
        raise CleanError("could not read the animation inside this WebP. Save it as a GIF or MP4 and try again")
    return out.getvalue()
