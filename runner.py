"""Queue execution shared by preflight, live runs, watch mode and retries."""

import shutil
import threading

from media import encode_movie
from planning import destinations
from preflight import check, estimate, size
from stitcher import stitch


class Halt(Exception):
    pass


class Control:
    """Pause between files or frames, and let Stop interrupt a paused queue."""

    def __init__(self):
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.ready.set()

    def checkpoint(self):
        while not self.stop.is_set():
            if self.ready.wait(0.15):
                if not self.stop.is_set():
                    return
                break
        raise Halt()


def process(items, opts, control, report, progress, deep=False, retry=None, overrides=None):
    failures = set()
    destinations(items, opts, overrides)
    # A job can write two formats. Retry only the format that failed,
    # preserving a successful companion image from the previous run.
    if retry is not None:
        active = []
        for job in items:
            if job.identity not in retry:
                continue
            suffixes = retry[job.identity]
            if suffixes:
                job.outputs = [p for p in job.outputs if p.suffix in suffixes]
            active.append(job)
        items = active
    if not items:
        raise ValueError("No jobs match the current inputs and frame range.")
    checkpoint = control.checkpoint
    # Standalone preflight uses the whole progress bar. A normal run first
    # checks the inputs and reserves the remaining progress for writing files.
    portion = 1 if deep else 0.18
    storage = check(items, opts, deep, checkpoint, lambda value: progress(value * portion))
    for line in storage:
        report("Storage", line)
    for job in items:
        for note in job.notes:
            report("Warning", f"{job.name} — {note}")
        if job.error:
            naming = job.meta is None and (
                "Cannot determine" in job.error or "No matching inputs" in job.error
            )
            report("Skipped" if naming else "Failed", f"{job.label} — {job.error}")
            if not naming:
                failures.add((job.identity, None))
        elif not job.outputs:
            report("Skipped", f"{job.label} — already exported")
        else:
            m = job.meta
            text = f"{m.width} × {m.height}"
            if job.kind != "EXR":
                text += f"   {m.count} frames at {float(m.fps):g} fps"
            report(
                "Ready", f"{text}    ~{size(job.estimate)}    " + ", ".join(map(str, job.outputs))
            )
    if deep:
        return failures
    for i, job in enumerate(items):
        checkpoint()
        if job.error or not job.outputs:
            continue
        for part, out in enumerate(job.outputs):
            checkpoint()

            # Give each job the same share of the bar. Split that share across
            # its requested outputs, such as a full EXR and a smaller JPEG.
            job_share = (1 - portion) / len(items)
            output_share = job_share / len(job.outputs)
            start = portion + i * job_share + part * output_share

            def tick(value, base=start, share=output_share):
                progress(base + share * value)

            try:
                # A long queue can outlive the original preflight. Check the
                # destination and available space again immediately before export.
                if out.exists() and not opts.overwrite:
                    report("Skipped", f"{out} — already exists")
                    continue
                out.parent.mkdir(parents=True, exist_ok=True)
                if shutil.disk_usage(out.parent).free < estimate(job.meta, opts, out.suffix):
                    raise ValueError("Insufficient free space for estimated output.")
                report("Running", str(out))
                if job.kind == "EXR":
                    color = None if out.suffix == ".exr" else opts.color
                    stitch(
                        list(map(str, job.frames[0])),
                        str(out),
                        not opts.alpha,
                        color,
                        tick,
                        depth=16 if "16-bit" in opts.fmt else 8,
                    )
                else:
                    encode_movie(job, out, opts, tick, checkpoint)
                report("Saved", str(out))
                tick(1)
            except Halt:
                raise
            except Exception as exc:  # noqa: BLE001 - Isolate codec failures to this output.
                failures.add((job.identity, out.suffix))
                report("Failed", f"{out} — {exc}")
    return failures


def retry_map(failures):
    result = {}
    for key, suffix in failures:
        result.setdefault(key, set())
        if suffix:
            result[key].add(suffix)
    return result
