"""Size-ratio targeted video compression.

Encodes a video so the output is approximately `input_size / ratio` bytes
(e.g. ratio=1000 -> 1000:1). The bitrate budget is derived from the target
size and duration, a resolution/framerate rung is picked to match that
budget, and two-pass encoding plus a verification retry keeps the result
inside the budget.

Ratios like 1000:1 are only reachable by discarding information: the
resolution, framerate and audio of the output are chosen to fit the budget,
not to preserve fidelity. No lossless codec can guarantee any fixed ratio.
"""

import json
import math
import os
import shlex
import subprocess
import sys
import tempfile

# (max kbps for the rung, width, fps)
LADDER = [
    (400, 854, 30),
    (200, 640, 25),
    (100, 480, 20),
    (50, 384, 15),
    (25, 320, 15),
    (12, 256, 12),
    (0, 192, 8),
]

AUDIO_MIN_KBPS = 40
AUDIO_KBPS = 8


def probe(path):
    out = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries",
            "format=duration,size:stream=codec_type,width,height",
            "-of", "json", path,
        ],
        capture_output=True, text=True, check=True,
    ).stdout
    data = json.loads(out)
    duration = float(data["format"]["duration"])
    size = int(data["format"].get("size") or os.path.getsize(path))
    has_audio = any(s.get("codec_type") == "audio" for s in data.get("streams", []))
    return duration, size, has_audio


def available_codec():
    encoders = subprocess.run(
        ["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True
    ).stdout
    override = os.environ.get("RATIO_CODEC")
    if override and override in encoders:
        return override
    for name in ("libsvtav1", "libaom-av1", "libx265", "libx264"):
        if name in encoders:
            return name
    raise RuntimeError("no usable video encoder found in ffmpeg")


def rung_for(video_kbps):
    """Pick the (width, fps) the given video bitrate can still carry."""
    for limit, width, fps in LADDER:
        if video_kbps >= limit:
            return width, fps
    raise AssertionError("unreachable: ladder must end with a 0 rung")


def plan(size, duration, ratio, has_audio):
    """Return (target_bytes, video_kbps, audio_kbps, width, fps)."""
    target = max(1024, int(size / ratio))
    total_kbps = target * 8 / 1000.0 / max(duration, 0.1)
    audio_kbps = AUDIO_KBPS if (has_audio and total_kbps >= AUDIO_MIN_KBPS) else 0
    # keep ~6% headroom for container overhead
    video_kbps = max(4.0, total_kbps * 0.94 - audio_kbps)
    width, fps = rung_for(video_kbps)
    return target, video_kbps, audio_kbps, width, fps


def _encode_cmd(codec, src, dst, video_kbps, audio_kbps, width, fps, passlog, npass):
    vf = "scale={}:-2:flags=bicubic,fps={}".format(width, fps)
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", src,
           "-c:v", codec, "-b:v", "{}k".format(int(math.ceil(video_kbps))),
           "-vf", vf, "-pix_fmt", "yuv420p"]
    if codec in ("libaom-av1", "libsvtav1"):
        cmd += ["-cpu-used", "6", "-row-mt", "1"]
    elif codec in ("libx265", "libx264"):
        cmd += ["-preset", "slow"]
    if npass:
        cmd += ["-pass", str(npass), "-passlogfile", passlog]
    if audio_kbps:
        cmd += ["-c:a", "libopus", "-b:a", "{}k".format(int(audio_kbps)), "-ac", "1", "-ar", "16000"]
    else:
        cmd += ["-an"]
    if npass == 1:
        cmd += ["-f", "matroska", os.devnull]
    else:
        cmd += [dst]
    return cmd


def compress_to_ratio(src, dst, ratio=1000, attempts=3, log=None):
    """Encode `src` into `dst` at approximately 1:`ratio` of the input size.

    Returns a dict with the achieved size, ratio and the settings used.
    """
    duration, size, has_audio = probe(src)
    codec = available_codec()
    target, video_kbps, audio_kbps, width, fps = plan(size, duration, ratio, has_audio)
    passlog = os.path.join(tempfile.gettempdir(), "ratio-{}".format(os.getpid()))

    out_size = 0
    for attempt in range(1, attempts + 1):
        for npass in (1, 2):
            cmd = _encode_cmd(codec, src, dst, video_kbps, audio_kbps, width, fps, passlog, npass)
            if log:
                log(" ".join(shlex.quote(c) for c in cmd))
            subprocess.run(cmd, check=True)
        out_size = os.path.getsize(dst)
        if out_size <= target or attempt == attempts:
            break
        video_kbps = max(4.0, video_kbps * (target / out_size) * 0.95)
        width, fps = rung_for(video_kbps)

    for suffix in ("-0.log", "-0.log.mbtree"):
        try:
            os.remove(passlog + suffix)
        except OSError:
            pass

    return {
        "input_bytes": size,
        "output_bytes": out_size,
        "target_bytes": target,
        "ratio": size / out_size if out_size else 0,
        "codec": codec,
        "width": width,
        "fps": fps,
        "video_kbps": round(video_kbps, 2),
        "audio_kbps": audio_kbps,
    }


def main(argv):
    if len(argv) < 3:
        print("usage: ratio_engine.py <input> <output> [ratio]")
        return 2
    ratio = float(argv[3]) if len(argv) > 3 else 1000.0
    info = compress_to_ratio(argv[1], argv[2], ratio, log=lambda c: print("+", c))
    print(json.dumps(info, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
