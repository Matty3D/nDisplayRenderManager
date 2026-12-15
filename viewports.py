"""Viewport naming rules shared by loose files, folders and watch mode."""

import re
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

VP = re.compile(r"(?:(.+)[._-])?VP_(\d+)(?:[._-](\d+))?", re.IGNORECASE)
DIRECTIONS = ("Left", "Center", "Right")
_direction = "(?P<direction>" + "|".join(DIRECTIONS) + ")"
_frame = r"(?:[._ -](?P<frame>\d+))?"
_trailing = re.compile(r"(?:(?P<name>.+)[._ -])?" + _direction + _frame, re.IGNORECASE | re.ASCII)
_leading = re.compile(_direction + r"[._ -](?P<name>.+?)" + _frame, re.IGNORECASE | re.ASCII)
_number = re.compile(r"(.*?)[._ -]?([0-9]+)")
UNKNOWN_ORDER = (
    "Cannot determine stitch order. Use VP_0, Left/Center/Right or a shared name ending in numbers."
)


class Viewport(NamedTuple):
    name: str
    index: int
    frame: str | None
    scheme: str

    def key(self, folder):
        return folder, self.name.casefold(), self.frame, self.scheme


def viewport(path) -> Viewport | None:
    return parse_stem(path.stem if isinstance(path, Path) else Path(path).stem)


@lru_cache(maxsize=4096)
def parse_stem(stem: str) -> Viewport | None:
    # An explicit viewport followed by a frame number takes precedence over a suffix.
    if re.search(r"_merged\d*$", stem, re.IGNORECASE):
        return None
    match = VP.fullmatch(stem)
    if match:
        name, index, frame = match.groups()
        return Viewport(name or "", int(index), frame, "vp")
    match = _trailing.fullmatch(stem) or _leading.fullmatch(stem)
    if match:
        index = DIRECTIONS.index(match["direction"].title())
        return Viewport(match["name"] or "", index, match["frame"], "direction")
    match = _number.fullmatch(stem)
    if match:
        name, index = match.groups()
        return Viewport(name, int(index), None, "number")
    return None


def issue(paths, count):
    """Return a warning for ambiguous sets, or an empty string for valid ones."""
    paths = [Path(p) for p in paths]
    views = [parse_stem(p.stem) for p in paths]
    if not views or not all(views):
        return UNKNOWN_ORDER
    first = views[0]
    key = first.key(paths[0].parent)
    if any(v.key(p.parent) != key for p, v in zip(paths, views)):
        return "Use one folder, shot, frame and naming convention per stitch."
    ids = [v.index for v in views]
    # Simple suffixes are ordered labels and may have gaps, such as 1, 2, 10.
    # Explicit VP indices must be consecutive and start at zero.
    if first.scheme == "number":
        if len(set(ids)) != len(ids):
            return "Duplicate numerical suffix"
        if len(ids) < 2:
            return "Need at least two files with the same name before the number."
        if count and len(ids) != count:
            return f"Expected {count} VPs, found {len(ids)} numbered files"
        return ""
    if first.scheme == "direction":
        for i, direction in enumerate(DIRECTIONS):
            if ids.count(i) > 1:
                return "Duplicate " + direction
        missing = [name for i, name in enumerate(DIRECTIONS) if i not in ids]
        if missing:
            return "Missing " + ", ".join(missing)
        if count and count != len(DIRECTIONS):
            return "Left, Center, Right require 3 VPs"
        return ""
    if len(set(ids)) != len(ids):
        return "Duplicate VP number"
    # Auto can catch gaps up to the highest observed VP. Only an exact
    # expected count can reveal a missing final viewport.
    required = set(range(count or min(max(ids) + 1, 1000)))
    missing = required - set(ids)
    if missing:
        return "Missing " + ", ".join("VP_" + str(i) for i in sorted(missing)[:8])
    if count and set(ids) != required:
        return "Unexpected VP number"
    if len(ids) < 2:
        return "Fewer than two inputs"
    return ""
