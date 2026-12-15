"""Streaming high precision still and movie exports. Only one EXR frame is resident."""

import os
import subprocess
import tempfile
from contextlib import closing, contextmanager
from fractions import Fraction
from pathlib import Path

import Imath
import numpy as np
import OpenEXR

import video_stitcher as video
from notch_encoder import write_movie
from stitcher import color_processor, convert_rgb, quantize

PROFILES = ("422 Proxy", "422 LT", "422", "422 HQ", "4444", "4444 XQ")
RATES = ("23.976", "24", "25", "29.97", "30", "48", "50", "59.94", "60", "120")
NOTCH = "NotchLC (experimental)"
CODECS = ("ProRes", NOTCH)


def rate(value):
    # Labels in the menu are rounded. Encode the exact broadcast frame rate.
    aliases = {"23.976": "24000/1001", "29.97": "30000/1001", "59.94": "60000/1001"}
    return Fraction(aliases.get(value, value))


def run(args, data=None):
    result = subprocess.run(
        args,
        check=False,
        input=data,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        creationflags=video.CREATE_NO_WINDOW,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", "replace")[-1500:] or "FFmpeg failed.")


def raw_format(alpha):
    return "rgba64le" if alpha else "rgb48le"


def save_16bit(pixels, filename):
    h, w, c = pixels.shape
    ff = video.executable_paths()[0]
    pix = raw_format(c == 4)
    # PNG stores 16-bit samples in big-endian order. FFmpeg handles the
    # byte swap while reading the little-endian buffer from NumPy.
    codec = (
        ["-c:v", "png", "-pix_fmt", pix.replace("le", "be")]
        if filename.lower().endswith(".png")
        else ["-c:v", "tiff", "-pix_fmt", pix, "-compression_algo", "deflate"]
    )
    run(
        [
            ff,
            "-v",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            pix,
            "-s",
            f"{w}x{h}",
            "-i",
            "pipe:0",
            "-frames:v",
            "1",
            *codec,
            "-f",
            "image2",
            "-update",
            "1",
            filename,
        ],
        memoryview(pixels).cast("B"),
    )


def _channel(source, name, shape):
    """Read half or full precision samples into a uniform float array for OCIO."""
    raw = source.channel(name, Imath.PixelType(Imath.PixelType.FLOAT))
    return np.frombuffer(raw, np.float32).reshape(shape)


def exr_pixels(paths, options, alpha, processor=None):
    tiles = []
    for path in paths:
        source = OpenEXR.InputFile(str(path))
        try:
            header = source.header()
            box = header["dataWindow"]
            shape = (box.max.y - box.min.y + 1, box.max.x - box.min.x + 1)

            rgb = np.stack([_channel(source, c, shape) for c in "RGB"], axis=-1)
            encoded = convert_rgb(rgb, options, 16, processor)
            if alpha:
                a = (
                    quantize(_channel(source, "A", shape).copy(), 16)
                    if "A" in header["channels"]
                    else np.full(shape, 65535, dtype="<u2")
                )
                encoded = np.dstack((encoded, a))
            tiles.append(encoded)
        finally:
            source.close()
    return np.concatenate(tiles, axis=1) if len(tiles) > 1 else tiles[0]


@contextmanager
def temporary_movie(dest):
    fd, name = tempfile.mkstemp(prefix=".prores-stitch-", suffix=".mov", dir=dest.parent)
    os.close(fd)
    try:
        yield name
    finally:
        Path(name).unlink(missing_ok=True)


@contextmanager
def pipe(args, writing):
    # Put diagnostics in a temporary file. An unread stderr pipe could fill
    # and stall FFmpeg while we wait for the next frame on the other pipe.
    with (
        tempfile.TemporaryFile() as errors,
        subprocess.Popen(
            args,
            stdin=subprocess.PIPE if writing else subprocess.DEVNULL,
            stdout=subprocess.DEVNULL if writing else subprocess.PIPE,
            stderr=errors,
            creationflags=video.CREATE_NO_WINDOW,
        ) as proc,
    ):
        stream = proc.stdin if writing else proc.stdout
        try:
            yield stream
            stream.close()
        except BrokenPipeError:
            pass
        except BaseException:
            proc.kill()
            raise
        if proc.wait():
            errors.seek(0)
            raise RuntimeError(errors.read().decode("utf8", "replace")[-1500:] or "FFmpeg failed.")


def decode_movies(ff, paths, meta, alpha, checkpoint):
    args = [ff, "-v", "error", "-xerror"]
    filters = []
    # Trim each viewport to the same frame interval and reset timestamps
    # before stacking. The FFmpeg end frame is exclusive.
    for i, p in enumerate(paths):
        args += ["-i", str(p)]
        filters.append(
            f"[{i}:v:0]trim=start_frame={meta.start}:end_frame={meta.start + meta.count},"
            f"setpts=PTS-STARTPTS,format={raw_format(alpha)}[v{i}]"
        )
    stack = "".join(f"[v{i}]" for i in range(len(paths)))
    filters.append(
        stack + (f"hstack=inputs={len(paths)}:shortest=1" if len(paths) > 1 else "null") + "[out]"
    )
    args += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[out]",
        "-fps_mode",
        "passthrough",
        "-f",
        "rawvideo",
        "-pix_fmt",
        raw_format(alpha),
        "pipe:1",
    ]
    shape = (meta.height, meta.width, 4 if alpha else 3)
    with pipe(args, False) as stream:
        for _ in range(meta.count):
            checkpoint()
            nbytes = 2 * int(np.prod(shape))
            data = stream.read(nbytes)
            if len(data) != nbytes:
                raise ValueError(
                    "Movie ended early. Run a full preflight to locate damaged frames."
                )
            yield np.frombuffer(data, dtype="<u2").reshape(shape)


def encode_movie(job, dest, opts, progress, checkpoint):
    meta = job.meta
    ff, probe = video.executable_paths()
    notch = opts.codec == NOTCH
    profile = PROFILES.index(opts.profile)
    alpha = opts.alpha and (notch or profile >= 4)
    is_mov = job.kind == "ProRes"
    audio = is_mov and opts.audio and meta.audio
    # Both decoders yield one 16-bit RGB or RGBA frame at a time. A long
    # sequence therefore fits in memory without caching the entire shot.
    if is_mov:
        source = decode_movies(ff, job.frames[0], meta, alpha, checkpoint)
    else:
        processor = color_processor(opts.color)

        def sequence():
            for paths in job.frames:
                checkpoint()
                yield exr_pixels(paths, opts.color, alpha, processor)

        source = sequence()

    def frames():
        for i, frame in enumerate(source):
            if frame.shape[:2] != (meta.height, meta.width):
                raise ValueError("Input size changed after preflight.")
            yield frame
            progress(0.95 * (i + 1) / meta.count)

    with temporary_movie(dest) as temp, closing(source):
        if notch:
            write_movie(temp, frames(), meta.width, meta.height, meta.fps, alpha)
        else:
            pix = "yuva444p10le" if alpha else ("yuv444p10le" if profile >= 4 else "yuv422p10le")
            args = [
                ff,
                "-v",
                "error",
                "-y",
                "-f",
                "rawvideo",
                "-pix_fmt",
                raw_format(alpha),
                "-video_size",
                f"{meta.width}x{meta.height}",
                "-framerate",
                str(meta.fps),
                "-i",
                "pipe:0",
                "-vf",
                "scale=out_color_matrix=bt709:out_range=tv",
                "-colorspace",
                "bt709",
                "-c:v",
                "prores_ks",
                "-profile:v",
                str(profile),
                "-pix_fmt",
                pix,
                temp,
            ]
            with pipe(args, True) as stream:
                for frame in frames():
                    stream.write(memoryview(frame).cast("B"))
        checkpoint()
        with temporary_movie(dest) as mux:
            final = temp
            if audio:
                run(
                    [
                        ff,
                        "-v",
                        "error",
                        "-y",
                        "-i",
                        temp,
                        "-ss",
                        str(float(meta.start / meta.fps)),
                        "-i",
                        str(job.frames[0][0]),
                        "-map",
                        "0:v:0",
                        "-map",
                        "1:a:0",
                        "-c:v",
                        "copy",
                        "-c:a",
                        "pcm_s24le",
                        "-t",
                        str(float(meta.count / meta.fps)),
                        mux,
                    ]
                )
                final = mux
            # Keep the original destination intact until the new movie passes
            # verification, including a full decode for experimental NotchLC.
            info = video.probe_clip(probe, final)
            if (info["width"], info["height"], info["frames"], info["fps"], info["codec"]) != (
                meta.width,
                meta.height,
                meta.count,
                meta.fps,
                "notchlc" if notch else "prores",
            ):
                raise ValueError("Movie verification failed. Check the frame count, size and rate.")
            if audio and not info["audio"]:
                raise ValueError("The requested audio track was not written.")
            if notch:
                run([ff, "-v", "error", "-xerror", "-i", final, "-map", "0:v:0", "-f", "null", "-"])
            os.replace(final, dest)
    progress(1)
