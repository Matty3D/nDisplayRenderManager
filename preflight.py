"""Read-only inspection and storage budgeting for a snapshot of the queue."""

import os
import shutil
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction

import OpenEXR

from media import NOTCH, PROFILES, rate, run
from stitcher import color_processor
from video_stitcher import executable_paths, probe_clip


@dataclass
class Media:
    width: int
    height: int
    count: int = 1
    fps: Fraction = Fraction(24)
    audio: bool = False
    start: int = 0
    pixel_bytes: int = 0


def size(n):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or unit == "TiB":
            return f"{n:.1f} {unit}"
        n /= 1024


def read_exr(path, opts, deep):
    try:
        source = OpenEXR.InputFile(str(path))
        try:
            if not source.isComplete():
                raise ValueError("Incomplete EXR data")
            header = source.header()
            box = header["dataWindow"]
            w, h = box.max.x - box.min.x + 1, box.max.y - box.min.y + 1
            channels = {}
            for name, ch in header["channels"].items():
                # Reading every channel exposes corrupt pixels that a quick
                # header check before rendering would miss.
                if deep:
                    source.channel(name, ch.type)
                if not opts.alpha and name.split(".")[-1].lower() == "a":
                    continue
                if ch.xSampling != 1 or ch.ySampling != 1:
                    raise ValueError("Subsampled channel " + name)
                channels[name] = ch.type.v
            if not channels:
                raise ValueError("No output channels")
            if (opts.sequence or opts.fmt != "EXR") and not set("RGB").issubset(channels):
                raise ValueError("Missing R, G or B channel")
            return w, h, channels
        finally:
            source.close()
    except Exception as exc:
        raise ValueError(f"{path.name} — {exc}") from exc


def inspect(job, opts, deep, checkpoint):
    if job.kind == "ProRes":
        ff, fp = executable_paths()
        clips = []
        for p in job.frames[0]:
            checkpoint()
            clips.append(probe_clip(fp, str(p)))
            if deep:
                run(
                    [ff, "-v", "error", "-xerror", "-i", str(p), "-map", "0:v:0", "-f", "null", "-"]
                )
        first = clips[0]
        for key in ("height", "fps", "frames"):
            if any(c[key] != first[key] for c in clips):
                raise ValueError(
                    f"Inconsistent movie {key} — " + ", ".join(str(c[key]) for c in clips)
                )
        if any(abs(c["duration"] - first["duration"]) * first["fps"] > 0.5 for c in clips):
            raise ValueError("Movie durations differ by more than half a frame.")
        widths = [c["width"] for c in clips]
        start = opts.first or 0
        end = opts.last if opts.last is not None else first["frames"] - 1
        if end >= first["frames"] or start > end:
            raise ValueError(f"Movie range must be within 0–{first['frames'] - 1}.")
        meta = Media(
            sum(widths), first["height"], end - start + 1, first["fps"], first["audio"], start
        )
    else:
        # Views may have different widths, but every frame of a movie
        # must preserve the same layout and channel types.
        reference = None
        for idx, paths in enumerate(job.frames):
            tiles = []
            for p in paths:
                checkpoint()
                tiles.append(read_exr(p, opts, deep))
            if len({t[1] for t in tiles}) != 1:
                raise ValueError(
                    "Viewport heights differ — " + ", ".join(f"{w}×{h}" for w, h, c in tiles)
                )
            if any(t[2] != tiles[0][2] for t in tiles):
                raise ValueError("EXR channel names or bit depths do not match.")
            if reference and reference != tiles:
                raise ValueError(
                    f"Frame {job.numbers[idx]} changed resolution, viewport count or channels."
                )
            reference = tiles
        widths = [t[0] for t in reference]
        meta = Media(
            sum(widths),
            reference[0][1],
            len(job.frames),
            rate(opts.fps),
            pixel_bytes=sum((4, 2, 4)[i] for i in reference[0][2].values()),
        )
    if len(set(widths)) > 1:
        job.notes.append("Mixed viewport widths — " + ", ".join(map(str, widths)))
    if job.kind != "EXR":
        multiple = 4 if opts.codec == NOTCH else 2
        if meta.width % multiple or meta.height % multiple or max(meta.width, meta.height) > 65535:
            raise ValueError(
                f"{opts.codec} needs dimensions divisible by {multiple} and below 65536."
            )
        if opts.alpha and opts.codec != NOTCH and PROFILES.index(opts.profile) < 4:
            raise ValueError("Choose 4444, 4444 XQ or NotchLC to keep alpha.")
    return meta


def estimate(meta, opts, suffix):
    pixels = meta.width * meta.height
    if suffix == ".mov":
        # Compressed sizes vary with image content. Budget audio scratch space separately.
        bpp = (
            (1.85 if opts.alpha else 1.35)
            if opts.codec == NOTCH
            else (0.13, 0.26, 0.34, 0.51, 0.8, 1.2)[PROFILES.index(opts.profile)]
            + (0.55 if opts.alpha else 0)
        )
        audio = int(576000 * meta.count / meta.fps) if opts.audio and meta.audio else 0
        return int(meta.count * (pixels * bpp + 2048)) + audio + 16384
    if suffix == ".exr":
        bpp = meta.pixel_bytes
    elif suffix == ".jpg":
        bpp = 1.5
    else:
        bpp = (4 if opts.alpha else 3) * (2 if "16-bit" in opts.fmt else 1)
    return int(pixels * bpp * 1.02) + 8192


def budget(items, opts):
    volumes = defaultdict(list)
    disks = {}
    for job in items:
        if job.error or not job.outputs:
            continue
        try:
            dest = job.outputs[0].parent
            if dest not in disks:
                parent = dest
                while not parent.exists() and parent != parent.parent:
                    parent = parent.parent
                if not parent.is_dir() or not os.access(parent, os.W_OK):
                    raise ValueError("Destination is not writable — " + str(parent))
                disks[dest] = (parent.resolve().anchor.casefold(), shutil.disk_usage(parent).free)
            drive, free = disks[dest]
            job.estimate = sum(estimate(job.meta, opts, p.suffix) for p in job.outputs)
            volumes[drive].append((job, free))
        except (ValueError, OSError) as exc:
            job.error = str(exc)
    lines = []
    for drive, entries in volumes.items():
        free = min(f for j, f in entries)
        required = sum(j.estimate for j, f in entries)
        # Only one audio mux runs at once. Allow room for its temporary
        # video in addition to the finished files on this drive.
        scratch = max((j.estimate for j, f in entries if j.meta.audio and opts.audio), default=0)
        summary = f"{drive}    ~{size(required)} output   /   {size(free)} free"
        if scratch:
            summary += f"   •   ~{size(scratch)} audio mux space"
        if required + scratch > free:
            for j, _ in entries:
                j.error = "Estimated output exceeds available space. Choose another destination."
        lines.append(summary)
    return lines


def check(items, opts, deep, checkpoint, progress):
    reference = {}
    if opts.mode == "ProRes" or "16-bit" in opts.fmt:
        executable_paths()
    if opts.sequence or (opts.mode == "EXR" and opts.fmt != "EXR"):
        if not all(opts.color[:3]) or not opts.color:
            raise ValueError("Choose both OCIO color spaces.")
        color_processor(opts.color)
    for i, job in enumerate(items):
        checkpoint()
        if not job.error:
            try:
                job.meta = inspect(job, opts, deep, checkpoint)
                key = job.folder, job.shot.casefold()
                if job.kind == "EXR":
                    shape = job.meta.width, job.meta.height
                    if reference.setdefault(key, shape) != shape:
                        job.notes.append("Stitched resolution changed across frames.")
                if not opts.overwrite:
                    for dest in job.outputs:
                        if dest.exists():
                            job.notes.append("Existing file will be skipped — " + str(dest))
                    job.outputs = [p for p in job.outputs if not p.exists()]
            # Let a Stop request reach the queue instead of treating it as bad media.
            except (OSError, ValueError, RuntimeError, KeyError, TypeError, ArithmeticError) as exc:
                job.error = str(exc)
        progress((i + 1) / len(items))
    return budget(items, opts)
