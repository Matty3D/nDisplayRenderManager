"""EXR stitching, color management and the main window lifecycle."""

import json
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox

try:
    import OpenEXR
    import PyOpenColorIO as ocio
    from tkinterdnd2 import TkinterDnD
except ImportError:
    tk.Tk().withdraw()
    messagebox.showerror(
        "Missing dependency",
        "A required package is missing. Run build.cmd from the source folder to install the required packages.",
    )
    sys.exit(1)


ACES = "ACES 2.0 CG (built-in)"


def read_config(path):
    if path == ACES:
        return ocio.Config.CreateFromBuiltinConfig("cg-config-v4.0.0_aces-v2.0_ocio-v2.5")
    return ocio.Config.CreateFromFile(path)


def color_processor(options):
    config_path, source, destination = options[:3]
    config = read_config(config_path)
    # The built-in sRGB choice is an ACES display view. Ordinary color
    # spaces in a custom configuration can be converted directly by name.
    if config_path == ACES and destination == "sRGB - Display":
        transform = ocio.DisplayViewTransform(
            src=source, display=destination, view="ACES 2.0 - SDR 100 nits (Rec.709)"
        )
        processor = config.getProcessor(transform).getDefaultCPUProcessor()
    else:
        processor = config.getProcessor(source, destination).getDefaultCPUProcessor()
    return processor


def quantize(pixels, depth):
    import numpy as np

    np.nan_to_num(pixels, copy=False, nan=0.0, posinf=1.0, neginf=0.0)
    np.clip(pixels, 0, 1, out=pixels)
    pixels *= (1 << depth) - 1
    return np.rint(pixels, out=pixels).astype("<u2" if depth == 16 else "u1")


def convert_rgb(pixels, options, depth=8, processor=None):
    (processor or color_processor(options)).applyRGB(pixels)
    return quantize(pixels, depth)


def stitch(paths, output, remove_alpha=True, jpeg_options=None, progress=None, *, depth=8):
    """Stitch scanlines without changing the channel precision of EXR output."""
    suffix = os.path.splitext(output)[1].lower()
    image_format = {
        ".jpg": "JPEG",
        ".jpeg": "JPEG",
        ".png": "PNG",
        ".tif": "TIFF",
        ".tiff": "TIFF",
    }.get(suffix)
    if image_format == "TIFF":
        depth = 16
    if not image_format and suffix != ".exr":
        raise ValueError("Choose an EXR, JPEG, PNG or TIFF output file.")
    if len(paths) < 2:
        raise ValueError("Select at least two EXR files.")
    if os.path.normcase(os.path.abspath(output)) in [
        os.path.normcase(os.path.abspath(p)) for p in paths
    ]:
        raise ValueError("Choose an output file that is different from the input files.")
    inputs = []
    try:
        widths, heights, headers = [], [], []
        for path in paths:
            f = OpenEXR.InputFile(path)
            inputs.append(f)
            h = f.header()
            box = h["dataWindow"]
            widths.append(box.max.x - box.min.x + 1)
            heights.append(box.max.y - box.min.y + 1)
            headers.append(h)
        if len(set(heights)) != 1:
            raise ValueError(
                "All images must have the same height. Input heights: "
                + ", ".join(map(str, heights))
            )

        def kept_channels(header):
            return {
                name: channel
                for name, channel in header["channels"].items()
                if not (remove_alpha and name.split(".")[-1].lower() == "a")
            }

        channels = kept_channels(headers[0])
        if not channels:
            raise ValueError("No channels remain after removing alpha.")
        for i, h in enumerate(headers):
            current = kept_channels(h)
            if set(current) != set(channels):
                raise ValueError(
                    f"Channel names differ in {os.path.basename(paths[i])}. Inputs must have matching channels."
                )
            for name, channel in current.items():
                original = channels[name]
                if (channel.type.v, channel.xSampling, channel.ySampling) != (
                    original.type.v,
                    original.xSampling,
                    original.ySampling,
                ):
                    raise ValueError(
                        f"Channel type or sampling differs for {name} in {os.path.basename(paths[i])}."
                    )
                if channel.xSampling != 1 or channel.ySampling != 1:
                    raise ValueError("Subsampled channels are not supported.")
        # EXR stores each channel separately. Join matching scanlines from
        # left to right as bytes, keeping half, float and integer data intact.
        result = {}
        for name, channel in channels.items():
            size = {0: 4, 1: 2, 2: 4}.get(channel.type.v)
            if size is None:
                raise ValueError(f"Unsupported pixel type in channel {name}.")
            data = [f.channel(name, channel.type) for f in inputs]
            rows = []
            for y in range(heights[0]):
                rows.extend(buf[y * w * size : (y + 1) * w * size] for buf, w in zip(data, widths))
            result[name] = b"".join(rows)
            if progress:
                progress(0.75 * len(result) / len(channels))
        if image_format:
            try:
                import numpy as np
                from PIL import Image
            except ImportError as exc:
                raise ValueError(f"{image_format} export requires NumPy and Pillow.") from exc
            missing = [name for name in ("R", "G", "B") if name not in result]
            if missing:
                raise ValueError(f"{image_format} export requires unlayered R, G, and B channels.")

            def channel_pixels(name):
                dtype = {0: np.uint32, 1: np.float16, 2: np.float32}[channels[name].type.v]
                return (
                    np.frombuffer(result[name], dtype=dtype)
                    .astype(np.float32)
                    .reshape(heights[0], sum(widths))
                )

            # Only display formats need the OCIO transform. Alpha is coverage,
            # so it is quantized separately and never color corrected.
            rgb = [channel_pixels(name) for name in "RGB"]
            pixels = np.ascontiguousarray(np.stack(rgb, axis=-1), dtype=np.float32)
            options = jpeg_options or (ACES, "ACEScg", "sRGB - Display", 95)
            encoded = convert_rgb(pixels, options, depth)
            if image_format != "JPEG" and "A" in result:
                encoded = np.dstack((encoded, quantize(channel_pixels("A"), depth)))
            save_options = (
                {"quality": options[-1], "subsampling": 0} if image_format == "JPEG" else {}
            )
            import tempfile

            fd, temporary = tempfile.mkstemp(
                prefix=suffix + "-stitch-",
                suffix=suffix,
                dir=os.path.dirname(os.path.abspath(output)),
            )
            os.close(fd)
            try:
                if depth == 16:
                    from media import save_16bit

                    save_16bit(encoded, temporary)
                else:
                    Image.fromarray(encoded).save(temporary, format=image_format, **save_options)
                os.replace(temporary, output)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
            return sum(widths), heights[0]
        header = OpenEXR.Header(sum(widths), heights[0])
        header["channels"] = channels
        # Write to a temporary sibling so a failed write cannot corrupt an existing output.
        import tempfile

        fd, temporary = tempfile.mkstemp(
            prefix=".exr-stitch-", suffix=".exr", dir=os.path.dirname(os.path.abspath(output))
        )
        os.close(fd)
        try:
            writer = OpenEXR.OutputFile(temporary, header)
            try:
                writer.writePixels(result)
            finally:
                writer.close()
            os.replace(temporary, output)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return sum(widths), heights[0]
    finally:
        for f in inputs:
            f.close()


class App(TkinterDnD.Tk):
    def __init__(self):
        super().__init__()
        self.title("nDisplay Render Manager")
        self.remove_alpha = tk.BooleanVar(value=True)
        self.batch_exclude = tk.StringVar()
        self.export_format = tk.StringVar(value="EXR")
        self.config_path = tk.StringVar()
        self.source_space = tk.StringVar()
        self.destination_space = tk.StringVar()
        self.status = tk.StringVar(value="Add at least two EXR files to get started.")
        from studio import build

        build(self)
        self.load_config(ACES)
        self.load_settings()
        self.video.load_settings()
        for queue in (self.queue, self.video.queue):
            queue.restore()
        self.protocol("WM_DELETE_WINDOW", self.close_app)

    def color_options(self):
        return self.config_path.get(), self.source_space.get(), self.destination_space.get(), 95

    def settings_path(self):
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(base, "EXR Stitcher", "settings.json")

    def load_settings(self):
        try:
            with open(self.settings_path(), encoding="utf-8") as f:
                settings = json.load(f)
            if not isinstance(settings, dict):
                raise TypeError("Invalid settings format")
            from planning import export_choice

            choice = export_choice(settings.get("export_format"))
            if choice in self.export_menu["values"]:
                self.export_format.set(choice)
            if isinstance(settings.get("remove_alpha"), bool):
                self.remove_alpha.set(settings["remove_alpha"])
            if isinstance(settings.get("auto_preview"), bool):
                self.auto_preview.set(settings["auto_preview"])
            exclude = settings.get("batch_exclude", "")
            if isinstance(exclude, str):
                self.batch_exclude.set(exclude)
            path = settings.get("config_path", "") if settings.get("ocio_version") == 2 else ""
            if isinstance(path, str) and path:
                self.load_config(
                    path, settings.get("source_space", ""), settings.get("destination_space", "")
                )
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, ocio.Exception, tk.TclError) as exc:
            self.status.set("Could not restore settings: " + str(exc))

    def close_app(self):
        if self.queue.busy or self.video.queue.busy:
            messagebox.showinfo(
                "Batch running",
                "Stop the batch and wait for the current set to finish before closing.",
            )
            return
        self.queue.persist()
        self.video.queue.persist()
        self.video.save_settings()
        settings = {
            "ocio_version": 2,
            "export_format": self.export_format.get(),
            "remove_alpha": self.remove_alpha.get(),
            "auto_preview": self.auto_preview.get(),
            "config_path": self.config_path.get(),
            "source_space": self.source_space.get(),
            "destination_space": self.destination_space.get(),
            "batch_exclude": self.batch_exclude.get(),
        }
        try:
            path = self.settings_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(settings, f, indent=2)
        except OSError as exc:
            messagebox.showwarning("Settings not saved", f"Could not save preferences: {exc}")
        self.destroy()

    def drop_files(self, event):
        return (self.video.queue if self.tabs.index("current") else self.queue).drop(event)

    def choose_config(self):
        path = filedialog.askopenfilename(
            title="Select an OCIO config",
            filetypes=[("OpenColorIO config", "*.ocio"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            self.load_config(path)
            self.status.set("Choose input and output color spaces.")
        except (OSError, ValueError, ocio.Exception, tk.TclError) as exc:
            messagebox.showerror("Could not load OCIO config", str(exc))

    def load_config(self, path, source="", destination=""):
        config = read_config(path)
        spaces = list(config.getColorSpaceNames())
        if not spaces:
            raise ValueError("The config contains no color spaces.")
        if path == ACES:
            source = source or "ACEScg"
            destination = destination or "sRGB - Display"
        self.config_path.set(path)
        self.source_space.set(source if source in spaces else "")
        self.destination_space.set(destination if destination in spaces else "")
        for menu in self.color_menus:
            menu["values"] = spaces
