"""Turns a GIF, video or picture into the square file the screen plays (uses ffmpeg)."""
import logging
import math
import os
import re
import shutil
import subprocess
import threading

from gifcooler_helper_scripts import displays
from gifcooler_helper_scripts.paths import STUDIO_LOG, WORK_DIR

log = logging.getLogger("studio.convert")

# TO ACCEPT ANOTHER FILE TYPE: add its ending to VIDEO_TYPES (moving) or IMAGE_TYPES (still), and
# ffmpeg's name for it to MEDIA_FORMATS below. A picture the browser cannot show (such as TIFF)
# must also be turned into PNG or JPG on the way in, the way photo.py does for iPhone photos.
# Edit your downloaded copy, then run install_click_here_setup.bat again.
VIDEO_TYPES = {".gif", ".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"}
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
LOW_PRIORITY = 0x00000040 if os.name == "nt" else 0
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
MAX_INPUT_MB = 500

# Inputs may only be ordinary media files on a disk. Without this, a "GIF" that is really a
# playlist could make ffmpeg try to open other files or addresses.
MEDIA_FORMATS = "mov,matroska,webm,avi,gif,gif_pipe,apng,image2,png_pipe,jpeg_pipe,mjpeg,bmp_pipe,webp_pipe"
LOCAL_ONLY = ["-protocol_whitelist", "file", "-format_whitelist", MEDIA_FORMATS]

# (frames per second, quality number where higher = smaller, longest allowed seconds)
# the longest clip saved for the screen; longer ones are trimmed in the app
MAX_SECONDS = 30
# longest source the trimmer can reach into
PREVIEW_SECONDS = 600
MIN_TRIM_SECONDS = 1.5  # anything shorter has nothing worth trimming
# What to try, in order, when a clip is over the size limit: (frames per second, quality number, share of the picked length).
# A higher quality number means a smaller, rougher file.
ATTEMPTS = {
    # keep the length, make it rougher. Shortening is only the last resort
    "quality": [(20, 26, 1), (20, 30, 1), (15, 32, 1), (15, 34, 1), (12, 36, 1), (10, 38, 1), (10, 42, 1),
                (10, 42, 0.66), (10, 42, 0.5), (10, 42, 0.33)],
    # keep it sharp, make it shorter
    "length": [(20, 26, 1), (20, 30, 1), (20, 30, 0.75), (20, 30, 0.5), (20, 30, 0.33), (15, 34, 0.33), (10, 40, 0.33)],
}


def resolve_ffmpeg():
    # deliberately not a setting: the settings file is shared by every Windows user
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg") or "ffmpeg"


class CleanError(Exception):
    pass


def too_large():
    return CleanError(f"the file is over {MAX_INPUT_MB} MB. Trim it first with any video or GIF editor")


def failed(details):
    """The converter's own words go to the log; people get plain ones."""
    log.error("conversion failed: %s", details)
    return CleanError(f"could not convert it. The file may be damaged, so try another copy of it. Details are saved in {STUDIO_LOG}")


def run(ffmpeg, args):
    command = [ffmpeg, "-y", "-hide_banner", "-nostdin"]
    for arg in args:
        command += LOCAL_ONLY + [arg] if arg == "-i" else [arg]
    try:
        result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, creationflags=LOW_PRIORITY | NO_WINDOW)
    except FileNotFoundError:
        raise CleanError("the video converter (ffmpeg) is missing. Run install_click_here_setup.bat again")
    except OSError:
        raise CleanError("the video converter (ffmpeg) could not start. Check whether your antivirus blocked it, then run install_click_here_setup.bat again")
    return result.returncode, result.stderr


def describe(ffmpeg, path):
    code, text = run(ffmpeg, ["-i", str(path)])
    duration = None
    match = re.search(r"Duration: (\d+):(\d+):(\d+\.?\d*)", text)
    if match:
        hours, minutes, seconds = match.groups()
        duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    video = re.search(r"Video: (\w+).*?, (\d{2,5})x(\d{2,5})", text)
    width, height = (int(video.group(2)), int(video.group(3))) if video else (None, None)
    # phone videos are stored sideways with a "turn me" note, which ffmpeg obeys when it converts
    if video and re.search(r"rotation of -?(90|270)(\.\d+)? degrees", text):
        width, height = height, width
    return {
        "has_video": bool(video),
        "codec": video.group(1) if video else None,
        "width": width,
        "height": height,
        "duration": duration,
        "text": text,
    }


ACTIVE_BACKGROUND = None


def background_source(size, fps):
    bg = ACTIVE_BACKGROUND
    if bg == "rainbow":
        phase = "2*PI*((X+Y)/(W+H)+T*0.2)"
        return (f"color=c=black:s={size}x{size}:r={fps},format=yuv420p,"
                f"geq=lum='150':cb='128+112*cos({phase})':cr='128+112*sin({phase})'")
    return f"color=c=0x{bg.lstrip('#')}:s={size}x{size}:r={fps}"


def filter_args(chain, size, fps):
    if not ACTIVE_BACKGROUND:
        return ["-vf", chain + ",format=yuv420p"]
    graph = (f"[0:v]{chain},format=rgba[fg];{background_source(size, fps)}[bg];"
             f"[bg][fg]overlay=shortest=1:format=auto,format=yuv420p[v]")
    return ["-filter_complex", graph, "-map", "[v]"]


def has_transparency(ffmpeg, source):
    if source.suffix.lower() not in {".gif", ".png", ".webp"}:
        return False
    code, text = run(ffmpeg, ["-i", str(source), "-frames:v", "30", "-vf",
                              "format=rgba,alphaextract,signalstats,metadata=print:key=lavfi.signalstats.YMIN",
                              "-f", "null", "-"])
    values = [float(v) for v in re.findall(r"YMIN=([\d.]+)", text)]
    return any(v < 250 for v in values)


def box_crop(box):
    ns = max(0.05, min(1.0, float(box["ns"])))
    nx = max(0.0, min(1.0, float(box["nx"])))
    ny = max(0.0, min(1.0, float(box["ny"])))
    return (f"crop=w='min(iw,ih)*{ns:.6f}':h='min(iw,ih)*{ns:.6f}':"
            f"x='min(iw*{nx:.6f},iw-ow)':y='min(ih*{ny:.6f},ih-oh)'")


def crop_filter(size, position, wide=True, period=10):
    if position == "pan":
        sweep = f"(1-cos(2*PI*t/{period}))/2"
        if wide:
            return f"crop={size}:{size}:(iw-{size})*{sweep}:0"
        return f"crop={size}:{size}:0:(ih-{size})*{sweep}"
    return f"crop={size}:{size}:(iw-{size})*{position}/100:(ih-{size})*{position}/100"


def fit_filter(size):
    """Shows the whole picture, centred. The empty sides are see-through if a background goes behind."""
    empty = "black@0" if ACTIVE_BACKGROUND else "black"
    shape = "format=rgba," if ACTIVE_BACKGROUND else ""
    return (f"scale={size}:{size}:force_original_aspect_ratio=decrease:flags=lanczos,{shape}"
            f"pad={size}:{size}:(ow-iw)/2:(oh-ih)/2:color={empty},setsar=1")


def encode_video(ffmpeg, source, target, size, fps, crf, max_seconds, position=50, start=0):
    if position == "fit":
        chain = f"fps={fps},{fit_filter(size)}"
    elif isinstance(position, dict):
        chain = f"fps={fps},{box_crop(position)},scale={size}:{size}:flags=lanczos,setsar=1"
    else:
        chain = (f"fps={fps},scale={size}:{size}:force_original_aspect_ratio=increase,"
                 f"{crop_filter(size, position)},setsar=1")
    skip = ["-ss", f"{start:.2f}"] if start else []
    return run(ffmpeg, ["-loglevel", "error"] + skip + ["-i", str(source), "-t", str(max_seconds)] + filter_args(chain, size, fps) + ["-an",
                        "-c:v", "libx264", "-profile:v", "high", "-preset", "veryfast", "-crf", str(crf),
                        "-threads", "1", "-movflags", "+faststart", str(target)])


def pan_period(wanted, duration):
    if not duration or duration >= wanted:
        return round(wanted, 3)
    return round(duration * max(1, round(wanted / duration)), 3)


def encode_pan(ffmpeg, source, target, size, fps, crf, period, wide, duration):
    loops = math.ceil(period / duration) if duration and duration < period else 1
    before_input = ["-stream_loop", str(loops - 1)] if loops > 1 else []
    chain = (f"fps={fps},scale={size}:{size}:force_original_aspect_ratio=increase,"
             f"{crop_filter(size, 'pan', wide, period)},setsar=1")
    return run(ffmpeg, ["-loglevel", "error"] + before_input + ["-i", str(source), "-t", str(period)] + filter_args(chain, size, fps) + [
                        "-an", "-c:v", "libx264", "-profile:v", "high", "-preset", "veryfast", "-crf", str(crf),
                        "-threads", "1", "-movflags", "+faststart", str(target)])


def check_output(ffmpeg, target, size):
    info = describe(ffmpeg, target)
    if not info["has_video"] or info["codec"] != "h264":
        raise failed("the output is not H.264 video")
    if (info["width"], info["height"]) != (size, size):
        raise failed(f"the output is {info['width']}x{info['height']}, expected {size}x{size}")
    code, text = run(ffmpeg, ["-v", "error", "-i", str(target), "-f", "null", "-"])
    if code != 0 or text.strip():
        raise failed(f"the output does not play back cleanly: {text.strip()[-500:]}")
    return info


def clean_pan(ffmpeg, source, target, config, info, wide, notes, max_bytes):
    size = displays.find().SIZE
    wanted = float(config.get("pan_seconds", 60))
    periods = []
    for factor in (1, 0.75, 0.5, 0.34):
        period = pan_period(wanted * factor, info["duration"])
        if period not in periods:
            periods.append(period)
    last_problem = ""
    for period in periods:
        for fps, crf in ((20, 28), (15, 34), (12, 38)):
            code, text = encode_pan(ffmpeg, source, target, size, fps, crf, period, wide, info["duration"])
            if code != 0 or not target.exists():
                last_problem = text.strip().splitlines()[-1] if text.strip() else "ffmpeg failed"
                continue
            if target.stat().st_size <= max_bytes:
                check_output(ffmpeg, target, size)
                notes.append(f"super slow pan: one trip across and back every {period:.0f} seconds")
                if period != periods[0]:
                    notes.append(f"pan sped up from {periods[0]:.0f}s to {period:.0f}s so the file fits under {config['max_file_mb']} MB")
                return target, notes, info
            last_problem = "too big"
    target.unlink(missing_ok=True)
    if last_problem == "too big":
        raise CleanError("could not fit a slow pan under the size limit. Choose a crop instead, or use a simpler GIF")
    raise failed(last_problem)


def clean_one(ffmpeg, source, final, config, position=50, background=None, start=0, length=None, smaller="quality"):
    global ACTIVE_BACKGROUND
    ACTIVE_BACKGROUND = background
    size = displays.find().SIZE
    max_bytes = int(config["max_file_mb"]) * 1024 * 1024
    notes = []
    if source.stat().st_size == 0:
        raise CleanError("the file is empty. Wait for it to finish downloading or copying, then add it again")
    if source.stat().st_size > MAX_INPUT_MB * 1024 * 1024:
        raise too_large()
    info = describe(ffmpeg, source)
    if not info["has_video"]:
        raise CleanError("this is not a readable GIF, image or video. It may be damaged, so try another copy of it")
    if info["width"] and (info["width"] != size or info["height"] != size):
        how = "all of it shown" if position == "fit" else "filled, edges cropped"
        notes.append(f"resized {info['width']}x{info['height']} -> {size}x{size} ({how})")

    wide = bool(info["width"] and info["height"] and info["width"] >= info["height"])
    is_still = source.suffix.lower() in IMAGE_TYPES
    if position == "pan" and (is_still or info["width"] == info["height"]):
        position = 50
    target = WORK_DIR / final.name
    target.unlink(missing_ok=True)
    if is_still:
        scale = (fit_filter(size) if position == "fit" else
                 f"{box_crop(position)},scale={size}:{size}:flags=lanczos" if isinstance(position, dict) else
                 f"scale={size}:{size}:force_original_aspect_ratio=increase,{crop_filter(size, position)}")
        picture = filter_args(scale, size, fps=1) if ACTIVE_BACKGROUND else ["-vf", scale]
        code, text = run(ffmpeg, ["-loglevel", "error", "-i", str(source)] + picture + ["-frames:v", "1",
                                  "-q:v", "3", str(target)])
        if code != 0 or not target.exists():
            raise failed(text.strip()[-500:])
        if target.stat().st_size > max_bytes:
            run(ffmpeg, ["-loglevel", "error", "-i", str(source)] + picture + ["-frames:v", "1",
                         "-q:v", "10", str(target)])
        return target, notes, info

    if position == "pan":
        return clean_pan(ffmpeg, source, target, config, info, wide, notes, max_bytes)

    # the part picked with the trimmer
    total = info["duration"] or 0
    start = max(0.0, min(float(start or 0), max(0.0, total - 1)))
    wanted = max(1.0, min(float(length or MAX_SECONDS), MAX_SECONDS))
    if total:
        wanted = min(wanted, max(1.0, total - start))
    last_problem = ""
    for index, (fps, crf, share) in enumerate(ATTEMPTS.get(smaller, ATTEMPTS["quality"])):
        max_seconds = round(max(1.0, wanted * share), 2)
        code, text = encode_video(ffmpeg, source, target, size, fps, crf, max_seconds, position, start)
        if code != 0 or not target.exists():
            last_problem = text.strip().splitlines()[-1] if text.strip() else "ffmpeg failed"
            continue
        if target.stat().st_size <= max_bytes:
            if share < 1:
                notes.append(f"shortened from {wanted:.0f}s to {max_seconds:.0f}s to fit under {config['max_file_mb']} MB")
            if total and total > max_seconds + 0.5:
                notes.append(f"kept {max_seconds:.0f}s of {total:.0f}s, starting at {start:.0f}s")
            if index > 0 and (fps, crf) != (20, 26):
                notes.append(f"compressed harder to fit under {config['max_file_mb']} MB")
            check_output(ffmpeg, target, size)
            return target, notes, info
        last_problem = "too big"
    target.unlink(missing_ok=True)
    if last_problem == "too big":
        raise CleanError(f"still over {config['max_file_mb']} MB at the lowest setting. Trim it to a shorter part, or use a calmer clip")
    raise failed(last_problem)


def screen_problem(ffmpeg, path, size, max_bytes):
    """Why a file must not be sent to the screen, or None. What the app saves always passes."""
    try:
        if path.stat().st_size > max_bytes:
            return "too big"
        info = describe(ffmpeg, path)
    except (OSError, CleanError):
        return None  # the check itself cannot run, which should not stop the screen
    if not info["has_video"] or (info["width"], info["height"]) != (size, size):
        return "wrong size"
    if path.suffix.lower() == ".mp4":
        fps = re.search(r"([\d.]+) fps", info["text"])
        if info["codec"] != "h264" or (fps and float(fps.group(1)) > 30):
            return "wrong video format"
    return None


PAN_ASPECT = 1.25


def browser_plays(info, suffix):
    """Whether Edge and Chrome can be counted on to play this video as it is."""
    if suffix not in {".mp4", ".m4v", ".webm"}:
        return False
    if info["codec"] == "h264":
        return bool(re.search(r"Video: h264[^\n]*?yuvj?420p(?!\d)", info["text"]))
    return info["codec"] in {"vp8", "vp9", "av1"}


def make_preview(ffmpeg, source, target):
    """A small H.264 copy for the editor. iPhone videos are usually HEVC, which browsers may not play."""
    shrink = "min(1,720/min(iw,ih))"
    see_through = target.suffix == ".webm"  # webm can keep a GIF's see-through parts, mp4 cannot
    temp = WORK_DIR / f"preview_{os.getpid()}_{threading.get_ident()}{target.suffix}"
    encoder = (["-c:v", "libvpx", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0", "-b:v", "1M", "-deadline", "realtime"]
               if see_through else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-movflags", "+faststart"])
    code, text = run(ffmpeg, ["-loglevel", "error", "-i", str(source), "-t", str(PREVIEW_SECONDS), "-vf",
                              f"scale=w='trunc(iw*{shrink}/2)*2':h='trunc(ih*{shrink}/2)*2',"
                              f"format={'yuva420p' if see_through else 'yuv420p'}", "-an"] + encoder + [str(temp)])
    if code != 0 or not temp.exists():
        temp.unlink(missing_ok=True)
        log.error("preview failed: %s", text.strip()[-500:])
        raise CleanError("could not make a preview of this video. Delete it and add it again, or try another copy")
    os.replace(temp, target)
