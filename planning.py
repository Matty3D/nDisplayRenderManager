"""Input grouping, frame ranges, destination templates and collision detection."""

import os
import re
import string
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from viewports import UNKNOWN_ORDER, issue, viewport

EXPORT_FORMATS = {
    "EXR": (".exr",),
    "JPEG": (".jpg",),
    "PNG": (".png",),
    "PNG 16-bit": (".png",),
    "TIFF 16-bit": (".tif",),
    "EXR + PNG 16-bit": (".exr", ".png"),
    "EXR + TIFF 16-bit": (".exr", ".tif"),
    "EXR + JPEG": (".exr", ".jpg"),
    "EXR + PNG": (".exr", ".png"),
}


def export_choice(value):
    # Settings from previous builds used "Both" for EXR and JPEG.
    return "EXR + JPEG" if value == "Both" else value


def output_extensions(kind, fmt):
    return (".mov",) if kind == "ProRes" else EXPORT_FORMATS[export_choice(fmt)]


def natural(p):
    return [int(x) if x.isdigit() else x.casefold() for x in re.split(r"(\d+)", p.name)]


def add_inputs(groups, paths):
    changed = set()
    seen = {p for group in groups.values() for p in group}
    for path in paths:
        if path in seen:
            continue
        seen.add(path)
        view = viewport(path)
        key = view.key(path.parent) if view else None
        groups.setdefault(key, []).append(path)
        if key:
            changed.add(key)
    for key in changed:
        groups[key].sort(key=lambda p: viewport(p).index)


MOV = "MOV viewports"
CLIP = "Single MOV"
VIEWS = "EXR viewports"
FRAMES = "EXR sequence"
VIDEO_INPUTS = (MOV, CLIP, VIEWS, FRAMES)
DEFAULT_NAME = "{name}_merged"
VIEWPORT_COUNTS = ("Auto", *map(str, range(2, 33)))


@dataclass
class Options:
    """Settings captured for one run. A zero viewport count means Auto."""

    mode: str = "EXR"
    source: str = VIEWS
    expected: int = 0  # Auto
    fmt: str = "EXR"
    first: int | None = None
    last: int | None = None
    directory: str = ""
    template: str = DEFAULT_NAME
    exclude: str = ""
    overwrite: bool = False
    color: tuple = ()
    alpha: bool = False
    audio: bool = True
    codec: str = "ProRes"
    profile: str = "422 HQ"
    fps: str = "24"
    watch: bool = False
    orders: dict = field(default_factory=dict)
    inputs: set = field(default_factory=set)
    claimed: set = field(default_factory=set)

    @property
    def input_ext(self):
        return ".mov" if self.source in (MOV, CLIP) else ".exr"

    @property
    def sequence(self):
        return self.mode == "ProRes" and self.source in (FRAMES, VIEWS)

    def selected(self, number):
        if number is None:
            return self.first is None and self.last is None
        return (self.first is None or int(number) >= self.first) and (
            self.last is None or int(number) <= self.last
        )


def group_inputs(groups, paths, source):
    """Group files by folder, shot, frame number and naming convention.

    The source selector tells us whether a trailing number is a viewport
    position (stitching) or the time index of a complete EXR frame.
    """
    if source in (VIEWS, MOV):
        add_inputs(groups, paths)
        return
    for path in paths:
        if source == CLIP:
            key = (path.parent, path.stem.casefold(), None, "clip")
        else:
            m = re.fullmatch(r"(.*?)[._ -]?(\d+)(?:_merged)?", path.stem, re.IGNORECASE)
            key = (path.parent, m[1].casefold(), m[2], "frame") if m else None
        files = groups.setdefault(key, [])
        if path not in files:
            files.append(path)


def manual(key):
    """Manual rows keep their destination folder, shot and frame when reordered."""
    return bool(key and key[3].startswith("manual:"))


def read_folder(folder, opts):
    paths = sorted(
        (
            p
            for p in folder.iterdir()
            if p.suffix.lower() == opts.input_ext
            and p not in opts.claimed
            and not p.name.startswith(".")
            and p.is_file()
            and (opts.source == FRAMES or not re.search(r"_merged\d*$", p.stem, re.IGNORECASE))
            and not (opts.exclude and opts.exclude.casefold() in p.name.casefold())
        ),
        key=natural,
    )
    groups = {}
    group_inputs(groups, paths, opts.source)
    apply_orders(groups, opts.orders)
    return groups


def order_key(key):
    # An order belongs to a shot. Deliberately leave the frame number out.
    folder, name, _, scheme = key
    return f"{str(folder).casefold()}|{name}|{scheme}"


def apply_orders(groups, orders):
    if not orders:
        return
    for key, paths in groups.items():
        if key and key[3] in ("direction", "vp", "number", "node"):
            order = orders.get(order_key(key))
            if order:
                ranks = {index: i for i, index in enumerate(order)}
                paths.sort(key=lambda p: ranks.get(viewport(p).order_id, len(order)))


def describe(key, paths, opts):
    if manual(key):
        # Manual membership overrides the filename rules only. Media checks,
        # frame continuity, expected count and destination protections still run.
        _, name, frame, _ = key
        if len(paths) < 2:
            return name, "Add another file to this manual stitch."
        if opts.expected and opts.expected != len(paths):
            return name, f"Expected {opts.expected} VPs, found {len(paths)}"
        if opts.sequence and frame is None:
            return name, "EXR movies need a frame number for each manual stitch."
        return name, ""
    if not key:
        if opts.source == FRAMES:
            return paths[
                0
            ].stem, "Expected frame numbers like Shot.0001.exr or Shot.0001_merged.exr."
        return paths[0].stem, UNKNOWN_ORDER
    if opts.source == CLIP:
        return paths[0].stem, ""
    if opts.source == FRAMES:
        stem = re.sub(r"[._ -]?\d+(?:_merged)?$", "", paths[0].stem, flags=re.IGNORECASE)
        return stem or paths[0].parent.name, ("Duplicate frame" if len(paths) > 1 else "")
    name = viewport(paths[0]).name or paths[0].parent.name or "Panorama"
    if opts.sequence and key[2] is None:
        return name, "Use a frame number after each view, or choose EXR sequence for single frames."
    return name, issue(paths, opts.expected)


@dataclass
class Task:
    """One output job. Each entry in frames lists the views from left to right.

    Stills have one entry. EXR movies have one per frame. For MOV inputs
    the single entry holds the synchronized clips that FFmpeg reads together.
    """

    kind: str
    folder: Path
    name: str
    shot: str
    frames: list
    numbers: list
    error: str = ""
    outputs: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    meta: object = None
    estimate: int = 0

    @property
    def identity(self):
        return str(self.folder / self.shot).casefold(), self.numbers[
            0
        ] if self.kind == "EXR" else None

    @property
    def label(self):
        return str(self.folder / self.name)


def gaps(numbers, first=None, last=None):
    values = sorted(map(int, numbers))
    if not values:
        return ""
    start = values[0] if first is None else first
    end = values[-1] if last is None else last
    missing = []
    # The extra value also catches a missing tail when an explicit end was set.
    for i in values + [end + 1]:
        if i < start:
            return f"Duplicate frame {i}"
        if i > start:
            missing.append(str(start) if i == start + 1 else f"{start}-{i - 1}")
        start = i + 1
    return "Missing frames " + ", ".join(missing[:8]) if missing else ""


def tasks(group_rows, opts):
    by_shot = defaultdict(list)
    for key, paths in group_rows:
        opts.inputs.update(paths)
        shot, error = describe(key, paths, opts)
        frame = key[2] if key else None
        if opts.input_ext == ".exr" and not opts.selected(frame):
            if frame is not None:
                continue
            error = error or "This range needs explicit frame numbers."
        # A corrected frame stays in its original shot alongside untouched frames.
        scheme = key[3].removeprefix("manual:") if key else "unknown"
        folder = key[0] if key else paths[0].parent
        by_shot[folder, shot.casefold(), scheme].append((frame, paths, error, shot))
    for (folder, base, scheme), rows in by_shot.items():
        shot = rows[0][3]
        if scheme == "node" and (folder, base, "vp") in by_shot:
            shot += "_nodes"
        if scheme == "direction" and any((folder, base, s) in by_shot for s in ("vp", "node")):
            shot += "_LCR"
        if scheme == "number" and any(
            (folder, base, s) in by_shot for s in ("vp", "direction", "node")
        ):
            shot += "_numbered"
        framed = [r[0] for r in rows if r[0] is not None]
        missing = gaps(framed, opts.first, opts.last) if not opts.watch else ""
        # A missing frame blocks a movie because skipping it would change the
        # timing. For stills, report the gap and keep the other frames usable.
        if opts.sequence:
            rows.sort(key=lambda row: int(row[0] or -1))
            errors = [f"Frame {n or '?'} — {e}" for n, p, e, _ in rows if e]
            if missing:
                errors.append(missing)
            yield Task(
                "Sequence",
                folder,
                shot,
                shot,
                [r[1] for r in rows],
                [r[0] for r in rows],
                "; ".join(errors[:6]),
            )
        else:
            for i, (frame, paths, error, _) in enumerate(rows):
                multi = len(rows) > 1 or (
                    frame is not None
                    and (opts.watch or opts.first is not None or opts.last is not None)
                )
                name = shot + "." + (frame or "unframed") if multi else shot
                task = Task(opts.mode, folder, name, shot, [paths], [frame], error)
                if missing and i == 0:
                    task.notes.append(missing)
                yield task


def destination(job, opts, ext):
    fields = {
        "name": job.name,
        "shot": job.shot,
        "folder": job.folder.name,
        "frame": job.numbers[0] or "",
        "first": job.numbers[0] or "",
        "last": job.numbers[-1] or "",
        "format": ext[1:],
        "codec": opts.codec.split()[0],
    }
    # A template chooses a filename only. Restrict it to the listed fields
    # and keep directory selection under the separate destination control.
    for _, token, spec, conversion in string.Formatter().parse(opts.template):
        if token is not None and (token not in fields or spec or conversion):
            raise ValueError(
                "Unknown template field. Use {name}, {shot}, {frame}, {first}, {last}, {folder}, {codec} or {format}."
            )
    stem = opts.template.format_map(fields)
    if (
        not stem.strip(" .")
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', stem)
        or os.path.isreserved(stem + ext)
    ):
        raise ValueError("Choose a valid filename template without folders or reserved characters.")
    folder = Path(opts.directory) if opts.directory else job.folder
    return folder / (stem + ext)


def plan(groups, folders, opts):
    # Explicitly joined files belong to exactly one row, even when a source
    # folder is rescanned during preflight or a retry.
    opts.claimed = {p for key, paths in groups.items() if manual(key) for p in paths}
    claimed_folders = {p.parent for p in opts.claimed}
    rows = list(groups.items())
    failures = []
    for folder in folders:
        try:
            scanned = read_folder(folder, opts)
            if not scanned and folder in claimed_folders:
                continue
            if not scanned or (
                opts.input_ext == ".exr"
                and all(k and k[2] is not None and not opts.selected(k[2]) for k in scanned)
            ):
                raise ValueError("No matching inputs in the selected range.")
            rows.extend(scanned.items())
        except (OSError, ValueError) as exc:
            failures.append(
                Task(opts.mode, folder, folder.name, folder.name, [[]], [None], str(exc))
            )
    return list(tasks(rows, opts)) + failures


def destinations(items, opts, overrides=None):
    # Check the whole queue before writing anything. A destination could
    # otherwise overwrite a source needed by a later job, even through a link.
    all_inputs = {p.resolve() for p in opts.inputs}
    all_inputs.update(p.resolve() for job in items for frame in job.frames for p in frame)
    planned = {}
    for job in items:
        if job.error:
            continue
        try:
            extensions = output_extensions(opts.mode, opts.fmt)
            job.outputs = [destination(job, opts, ext) for ext in extensions]
            if overrides and job.identity in overrides:
                job.outputs = [overrides[job.identity].with_suffix(ext) for ext in extensions]
            for path in job.outputs:
                key = path.resolve()
                if key in all_inputs:
                    raise ValueError(f"Output would replace an input — {path}")
                if key in planned:
                    planned[key].error = f"Duplicate destination — {path}"
                    raise ValueError(f"Duplicate destination — {path}")
                planned[key] = job
        except (OSError, ValueError) as exc:
            job.error = str(exc)
    return items
