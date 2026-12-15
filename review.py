"""Build a PDF contact sheet from merged stills and optional overhead views."""

import os
import re
import tempfile

from PIL import Image
from reportlab import rl_config
from reportlab.pdfgen.canvas import Canvas

rl_config.useA85 = 0


def review(folder, output, path=False):
    # Use one page per render even if the folder has both PNG and JPEG exports.
    by_name = {}
    for p in folder.iterdir():
        if p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".tiff", ".tif") or not p.is_file():
            continue
        key = p.stem.casefold()
        if key not in by_name or p.suffix.lower() == ".png":
            by_name[key] = p
    images = by_name.values()

    def order(p):
        return [int(x) if x.isdigit() else x.casefold() for x in re.split(r"(\d+)", p.name)]

    renders = sorted(
        [p for p in images if re.search(r"_merged\d*$", p.stem, re.IGNORECASE)], key=order
    )
    if not renders:
        raise ValueError(
            "No merged images found. Export JPEG, PNG or TIFF with a name ending in _merged."
        )
    tops = {p.stem[:-4].casefold(): p for p in images if p.stem.lower().endswith("_top")}
    numbered = sorted(
        [p for p in images if re.fullmatch(r"HighresScreenshot\d+", p.stem, re.IGNORECASE)],
        key=order,
    )
    cover = None
    if path:
        if not numbered or int(numbered[0].stem[17:]) != 0:
            raise ValueError("Path requires HighresScreenshot00000.")
        cover = numbered.pop(0)
    pairs = []
    for p in renders:
        label = re.sub("_merged", "", p.stem, flags=re.IGNORECASE)
        pairs.append((p, label, tops.get(label.casefold()) or tops.get(p.stem.casefold())))
    # Named overhead views take priority. Use numbered screenshots only
    # when there is exactly one for each remaining render.
    if numbered and len(numbered) != sum(t is None for _, _, t in pairs):
        raise ValueError(
            "Screenshot count does not match the unpaired renders. Check Path or use named _Top images."
        )
    fd, tmp = tempfile.mkstemp(dir=output.parent, suffix=".pdf")
    os.close(fd)
    try:
        c = Canvas(tmp, pagesize=(1440, 1000))
        c.setTitle(folder.name + " renders")

        def draw(p, y, w, h):
            with Image.open(p) as im:
                scale = min(w / im.width, h / im.height)
                dw, dh = im.width * scale, im.height * scale
            c.drawImage(str(p), 40, y - dh, dw, dh, mask="auto")

        def title(s, y=950):
            c.setFont("Helvetica-Bold", min(22, 1350 / c.stringWidth(s, "Helvetica-Bold", 1)))
            c.drawString(40, y, s)

        if cover:
            title("Path")
            draw(cover, 910, 1360, 860)
            c.showPage()
        for p, label, t in pairs:
            if not t and numbered:
                t = numbered.pop(0)
            c.setPageSize((1440, 1000 if t else 500))
            title(label, 950 if t else 450)
            draw(p, 910 if t else 420, 1360, 380)
            if t:
                title("Top down view", 495)
                draw(t, 460, 760, 420)
            c.showPage()
        c.save()
        os.replace(tmp, output)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return len(pairs) + bool(cover)
