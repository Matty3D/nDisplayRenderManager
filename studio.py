"""Dark Tk workspace shared by image and video jobs."""

import tkinter as tk
from tkinter import filedialog, ttk

from media import CODECS, NOTCH, PROFILES, RATES
from planning import (
    CLIP,
    EXPORT_FORMATS,
    FRAMES,
    MOV,
    VIDEO_INPUTS,
    VIEWPORT_COUNTS,
)
from tooltips import Tooltips, help_for

BG = "#101317"
PANEL = "#1b2027"
WELL = "#11151b"
TEXT = "#e8edf4"
DIM = "#9baabd"
ACCENT = "#5ce0c4"
LINE = "#313943"
FONT = "Segoe UI"

BUTTON_HELP = {
    "Browse": "Choose a destination for all exports. This selects Custom folder automatically.",
    "Open": "Load an OpenColorIO (.ocio) configuration, then choose the input and output color spaces. Both tabs share these settings.",
    "ACES": "Restore the bundled ACES 2.0 CG transform from ACEScg to sRGB display color.",
    "Watch folder…": "Choose an exact viewport count first. Image and MOV viewport queues can watch subfolders for sets that stay unchanged for 30 seconds. Existing outputs are skipped. Click again to stop.",
    "Create review PDF…": "Make a review page for each merged JPEG, PNG or TIFF. Use filenames ending in _merged and optional _Top images for overhead views.",
    "Expand  ↗": "Open the selected set at full resolution. Scroll to zoom, drag to pan and double-click to fit.",
    "Join": "Select files or jobs with Ctrl or Shift, then click Join (Ctrl+G). Or drag files onto a job. The target comes first. Ctrl+Z undoes the latest join. No files move on disk.",
    "More ▾": "Undo a join, restore automatic grouping, add subfolders, paste paths, refresh the file list, reorder items or clear the queue. F5 refreshes folder contents.",
    "Remove": "Remove the selected loose files, sets or source folders from the queue. Files stay on disk.",
    "Add folder": "Group matching files in one folder. To search nested folders, choose More and then Add subfolders.",
    "+  Add files": "Pick individual files for the current source. The queue groups viewports by folder, shot and frame. You can also press Ctrl+O.",
    "Run queue  ▶": "Check the current inputs and render valid jobs with these settings. Press Ctrl+Enter to run the queue.",
    "Preflight": "Decode the media and check for missing views or frames, incompatible files, destination conflicts and disk space. No exports are written.",
    "Stop": "End the run at a file or frame boundary. Completed files stay on disk. An interrupted movie will restart from its first selected frame.",
    "Pause": "Pause at the next file or frame boundary. Select Resume to continue the same run.",
    "Retry failed": "After correcting the problem, recheck and render only jobs that failed in the last run.",
    "View report": "Inspect estimates, output paths, warnings, skipped items and errors from the current or last run.",
}


def viewport_help(q):
    if q.active == FRAMES:
        return "EXR sequence takes one complete image per frame. Choose EXR viewports to stitch multiple views for each frame."
    if q.active == CLIP:
        return "Single MOV processes each clip separately. Choose MOV viewports to stitch synchronized clips together."
    return (
        "A viewport is one piece of the panorama. Auto uses filenames to count the views. "
        "For Node1VP_0 names, count all views across all nodes. Left, Center and Right require three. Choose an exact count to catch missing views or to watch a folder."
    )


def range_help(q):
    if q.active in (MOV, CLIP):
        return "Movie frames start at 0. Enter 0 through 23 for the first 24 frames. Leave either end blank to use the clip boundary."
    return (
        "Use the frame numbers in the filenames. In Shot_Left.0042.exr the frame is 42. "
        "Both limits are included. Leave both blank for all frames or unnumbered shots."
    )


def theme(app):
    app.configure(bg=BG)
    style = ttk.Style(app)
    style.theme_use("clam")
    app.option_add("*TCombobox.font", (FONT, -13))
    app.option_add("*TEntry.font", (FONT, -13))
    app.option_add("*TCombobox*Listbox.background", PANEL)
    app.option_add("*TCombobox*Listbox.foreground", TEXT)
    app.option_add("*TCombobox*Listbox.selectBackground", "#285451")
    app.option_add("*TCombobox*Listbox.font", (FONT, -13))
    style.configure(
        ".",
        background=PANEL,
        foreground=TEXT,
        font=(FONT, -13),
        borderwidth=0,
        darkcolor=LINE,
        lightcolor=LINE,
        bordercolor=LINE,
        focuscolor=LINE,
    )
    style.configure("Base.TFrame", background=BG)
    style.configure("Base.TLabel", background=BG)
    style.configure("Muted.TLabel", foreground=DIM, font=(FONT, -12))
    style.configure("Section.TLabel", foreground=TEXT, font=(FONT, -15, "bold"))
    style.configure("Cap.TLabel", foreground=ACCENT, font=(FONT, -11, "bold"))
    style.configure("TSeparator", background=LINE)
    style.configure(
        "TButton",
        background="#303946",
        font=(FONT, -13),
        padding=(11, 7),
        foreground=TEXT,
        relief="flat",
        anchor="center",
        borderwidth=0,
        width=0,
    )
    style.map(
        "TButton",
        background=[("disabled", "#242b34"), ("pressed", "#435364"), ("active", "#404d5c")],
        foreground=[("disabled", "#748090")],
    )
    style.configure(
        "Primary.TButton",
        background=ACCENT,
        foreground="#0d2925",
        font=(FONT, -13, "bold"),
        padding=(19, 9),
    )
    style.map(
        "Primary.TButton",
        background=[("disabled", "#29413e"), ("active", "#88efd9")],
        foreground=[("disabled", "#809692"), ("!disabled", "#0c2722")],
    )
    style.configure("Action.TButton", background="#24454a", foreground="#91efdc", padding=(14, 9))
    style.configure("Quiet.TButton", background=PANEL, foreground="#bbc9d9", padding=(8, 6))
    style.configure(
        "TCheckbutton",
        indicatorbackground=WELL,
        indicatorforeground=ACCENT,
        indicatorbordercolor=LINE,
        focuscolor=PANEL,
        indicatormargin=(0, 1, 6, 1),
    )
    style.map(
        "TCheckbutton",
        background=[("active", PANEL)],
        indicatorbackground=[("selected", "#18534e")],
    )
    style.configure(
        "TNotebook", background=BG, tabmargins=0, borderwidth=0, lightcolor=BG, darkcolor=BG
    )
    style.configure(
        "TNotebook.Tab", background=BG, foreground=DIM, padding=(20, 10), font=(FONT, -14, "bold")
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", PANEL), ("active", "#222a32")],
        foreground=[("selected", ACCENT), ("active", TEXT)],
        padding=[("selected", (20, 10))],
    )
    for widget in ("TEntry", "TCombobox"):
        style.configure(
            widget,
            padding=(6, 5),
            fieldbackground=WELL,
            foreground=TEXT,
            arrowcolor=DIM,
            selectbackground="#306057",
            insertcolor=TEXT,
            background="#29323c",
        )
        style.map(
            widget,
            fieldbackground=[("readonly", WELL), ("disabled", PANEL)],
            foreground=[("disabled", "#738094"), ("readonly", TEXT)],
            bordercolor=[("focus", ACCENT)],
            background=[("active", "#435363"), ("readonly", "#29323c")],
        )
    style.configure(
        "Treeview", background=WELL, fieldbackground=WELL, rowheight=28, indent=18, foreground=TEXT
    )
    style.map(
        "Treeview", background=[("selected", "#234d4d")], foreground=[("selected", "#b3fff0")]
    )
    style.configure(
        "Treeview.Heading",
        background="#262e39",
        foreground="#adbbcc",
        font=(FONT, -12, "bold"),
        padding=(7, 5),
        relief="flat",
    )
    style.map("Treeview.Heading", background=[("active", "#334151")])
    style.configure(
        "Vertical.TScrollbar", troughcolor=WELL, background="#394655", arrowcolor=DIM, arrowsize=12
    )
    style.map("Vertical.TScrollbar", background=[("disabled", WELL), ("active", "#4c5c70")])
    style.configure(
        "Horizontal.TProgressbar",
        background=ACCENT,
        troughcolor="#313c47",
        borderwidth=0,
        thickness=4,
    )


def build(app):
    """Create both tabs and route keyboard shortcuts to the active queue."""
    from batch_queue import Queue
    from video_stitcher import VideoTab

    app.geometry(
        f"{min(1320, app.winfo_screenwidth() - 36)}x{min(880, app.winfo_screenheight() - 95)}"
    )
    app.minsize(960, 620)
    theme(app)
    app.tips = Tooltips(app)
    head = ttk.Frame(app, style="Base.TFrame")
    head.pack(fill="x", padx=20, pady=(14, 8))
    logo = tk.Canvas(head, width=36, height=32, bg=BG, highlightthickness=0)
    logo.pack(side="left", padx=(0, 10))
    for x, dy, fill in [(0, 0, "#347e85"), (12, 3, ACCENT), (24, 0, "#3daea5")]:
        logo.create_polygon(
            x, 4 + dy, x + 10, 7 if x == 0 else 4 + dy, x + 10, 27 - dy, x, 29 - dy, fill=fill
        )
    ttk.Label(head, text="nDisplay", style="Base.TLabel", font=(FONT, -21, "bold")).pack(
        side="left"
    )
    ttk.Label(
        head, text="Render Manager", style="Base.TLabel", font=(FONT, -21), foreground="#b4c3d5"
    ).pack(side="left", padx=7)
    app.notify = tk.BooleanVar(value=True)
    app.auto_preview = tk.BooleanVar(value=True)
    notify = ttk.Checkbutton(head, text="Notify on completion", variable=app.notify)
    notify.pack(side="right", ipadx=6, ipady=4)
    help_for(
        notify,
        "Notify on completion",
        "Show a brief desktop message and play a sound when the render finishes.",
    )
    ttk.Label(
        head,
        text="Hover or press F1 for help",
        style="Base.TLabel",
        foreground=DIM,
        font=(FONT, -12),
    ).pack(side="right", padx=15)
    app.tabs = ttk.Notebook(app)
    app.tabs.pack(fill="both", expand=True, padx=16, pady=(2, 15))
    outer = ttk.Frame(app.tabs)
    app.video = VideoTab(app.tabs)
    app.tabs.add(outer, text="Image processing")
    app.tabs.add(app.video, text="Video processing")
    app.color_menus = []
    app.queue = Queue(outer, app, "EXR")
    app.video.queue = Queue(app.video, app.video, "ProRes")
    app.drop_target_register("DND_Files")
    app.dnd_bind("<<Drop>>", app.drop_files)
    app.tabs.bind("<<NotebookTabChanged>>", lambda e: current(app).changed())
    app.bind("<Control-o>", lambda e: current(app).pick())
    app.bind("<Control-Return>", lambda e: current(app).run())
    app.bind("<F5>", lambda e: current(app).refresh() if not current(app).busy else None)
    for var in (app.source_space, app.destination_space):
        var.trace_add("write", lambda *_: current(app).changed())


def current(app):
    return app.video.queue if app.tabs.index("current") else app.queue


def button(parent, label, fn, style="TButton", side="left", **kw):
    b = ttk.Button(parent, text=label, command=fn, style=style)
    b.pack(side=side, **kw)
    help_for(b, label.strip("+ ▾▶↗…"), BUTTON_HELP[label])
    return b


def row(parent, pady=4):
    f = ttk.Frame(parent)
    f.pack(fill="x", pady=pady)
    return f


def field(parent, title, var, values=None, *, tip):
    f = row(parent)
    label = ttk.Label(f, text=title, style="Muted.TLabel", width=13)
    label.pack(side="left")
    widget = (
        ttk.Combobox(f, textvariable=var, values=values, state="readonly", width=10)
        if values
        else ttk.Entry(f, textvariable=var)
    )
    widget.pack(side="right", fill="x", expand=True)
    heading = "Expected viewports" if title == "Expected VPs" else title
    help_for(label, heading, tip)
    help_for(widget, heading, tip)
    return widget


def section(p, text):
    ttk.Separator(p).pack(fill="x", pady=(11, 9))
    ttk.Label(p, text=text, style="Cap.TLabel").pack(anchor="w", pady=(0, 3))


def inspector(q, parent):
    a = q.app
    box = tk.Canvas(parent, bg=PANEL, highlightthickness=0, width=338)
    scroll = ttk.Scrollbar(parent, orient="vertical", command=box.yview)
    scroll.pack(side="right", fill="y")
    box.pack(side="left", fill="both", expand=True)
    box.configure(yscrollcommand=scroll.set)
    p = ttk.Frame(box, padding=(14, 9, 14, 14))
    slot = box.create_window(0, 0, window=p, anchor="nw")
    box.bind("<Configure>", lambda e: box.itemconfigure(slot, width=e.width))
    p.bind("<Configure>", lambda e: box.configure(scrollregion=box.bbox("all")))

    def wheel(e):
        if str(e.widget).startswith(str(parent)) and p.winfo_reqheight() > box.winfo_height():
            box.yview_scroll(-int(e.delta / 120) * 2, "units")

    a.bind("<MouseWheel>", wheel, add="+")
    video = q.mode == "ProRes"
    ttk.Label(p, text="Input & output", style="Section.TLabel").pack(anchor="w", pady=(0, 7))
    if video:
        q.source_menu = field(
            p,
            "Source",
            q.source,
            VIDEO_INPUTS,
            tip=(
                "Choose MOV viewports to stitch synchronized clips or Single MOV to convert each clip separately.\n\n"
                "Use EXR viewports for files like Shot_Left.0042.exr. Use EXR sequence for complete frames like Shot.0042.exr."
            ),
        )
        q.source_menu.bind("<<ComboboxSelected>>", q.switch_source)
    q.expected_menu = field(
        p, "Expected VPs", q.expected, VIEWPORT_COUNTS, tip=lambda: viewport_help(q)
    )
    rng = row(p)
    range_label = ttk.Label(rng, text="Frame range", width=13, style="Muted.TLabel")
    range_label.pack(side="left")
    help_for(range_label, "Frame range", lambda: range_help(q))
    for i, var in enumerate((q.first, q.last)):
        if i:
            ttk.Label(rng, text=" – ", style="Muted.TLabel").pack(side="left")
        entry = ttk.Entry(rng, textvariable=var, width=6)
        entry.pack(side="left", expand=True, fill="x")
        help_for(entry, "Last frame" if i else "First frame", lambda: range_help(q))
    q.range_hint = ttk.Label(p, style="Muted.TLabel", wraplength=304)
    q.range_hint.pack(anchor="w", pady=2)
    if video:
        field(
            p,
            "Codec",
            q.codec,
            CODECS,
            tip="Choose ProRes or experimental NotchLC for MOV output. ProRes needs even dimensions. NotchLC needs multiples of four. Test a short clip on your playback system.",
        )
        q.profile_menu = field(
            p,
            "Profile",
            q.profile,
            PROFILES,
            tip=lambda: (
                "Profiles apply to ProRes only. The built-in NotchLC encoder uses fixed settings."
                if q.codec.get() == NOTCH
                else "Proxy and LT make smaller files. 422 HQ gives higher quality. Select 4444 or 4444 XQ to retain transparency."
            ),
        )
        q.rate_menu = field(
            p,
            "Frame rate",
            q.fps,
            RATES,
            tip=lambda: (
                "MOV exports use the source frame rate. All clips in a stitch must have the same rate."
                if q.active in (MOV, CLIP)
                else "Choose how many EXR frames play each second. At 24 fps, 240 frames make a ten-second movie."
            ),
        )

        def keep():
            if (
                a.video.keep_alpha.get()
                and q.codec.get() != NOTCH
                and q.profile.get() not in PROFILES[4:]
            ):
                q.profile.set("4444")

        q.alpha_check = ttk.Checkbutton(
            p, text="Keep alpha", variable=a.video.keep_alpha, command=keep
        )
        q.alpha_check.pack(anchor="w", pady=(4, 1))
        help_for(
            q.alpha_check,
            "Keep alpha",
            "Preserve transparency when available. Enabling this switches a ProRes 422 profile to 4444. NotchLC also supports alpha.",
        )
        q.audio_check = ttk.Checkbutton(
            p, text="Keep first clip audio", variable=a.video.keep_audio
        )
        q.audio_check.pack(anchor="w", pady=2)
        help_for(
            q.audio_check,
            "Keep first clip audio",
            lambda: (
                "Use the first audio track from the leftmost clip when present. Other clips contribute video only."
                if q.active in (MOV, CLIP)
                else "EXR files contain no audio. This option is available for MOV inputs."
            ),
        )
        q.codec_hint = ttk.Label(p, style="Muted.TLabel", wraplength=299)
        q.codec_hint.pack(anchor="w", pady=(3, 0))
    else:
        a.export_menu = field(
            p,
            "Format",
            a.export_format,
            tuple(EXPORT_FORMATS),
            tip=(
                "EXR keeps source precision. JPEG makes a compact review copy. PNG and TIFF are lossless, with 16-bit options for finer gradients. Choose an EXR + option to save both files."
            ),
        )
        remove_alpha = ttk.Checkbutton(p, text="Remove alpha channel", variable=a.remove_alpha)
        remove_alpha.pack(anchor="w", pady=4)
        help_for(
            remove_alpha,
            "Remove alpha channel",
            "Clear this to preserve available transparency in EXR, PNG and TIFF. JPEG always discards alpha.",
        )
    section(p, "DESTINATION")
    field(
        p,
        "Save to",
        q.location,
        ("Source folder", "Custom folder", "Ask for loose files"),
        tip=(
            "Save beside the inputs, use a single custom folder or choose a path for each loose-file job. Folder jobs use their source folder when you choose Ask for loose files."
        ),
    )
    path = row(p)
    directory_field = ttk.Entry(path, textvariable=q.directory, width=15)
    directory_field.pack(side="left", fill="x", expand=True)
    help_for(
        directory_field,
        "Output folder",
        "Enter a full folder path or use Browse. Use a separate destination if your output names could be mistaken for input files.",
    )
    directory_field.bind(
        "<KeyRelease>", lambda e: q.location.set("Custom folder") if q.directory.get() else None
    )

    def choose():
        directory = filedialog.askdirectory(title="Select output folder")
        if directory:
            q.directory.set(directory)
            q.location.set("Custom folder")

    button(path, "Browse", choose, padx=(5, 0))
    field(
        p,
        "Filename",
        q.template,
        tip=(
            "Use {name}_merged for automatic names. For a sequence, {shot}_{frame}_merged produces names like City_0042_merged. "
            "The extension is added automatically. Keep the _merged ending for review PDFs."
        ),
    )
    ttk.Label(
        p,
        text="{name}  {shot}  {frame}  {folder}  {first}  {last}\n{format}  {codec}     Extension added automatically",
        style="Muted.TLabel",
    ).pack(anchor="w", pady=(0, 3))
    replace = ttk.Checkbutton(p, text="Replace existing outputs", variable=q.overwrite)
    replace.pack(anchor="w", pady=(4, 0))
    help_for(
        replace,
        "Replace existing outputs",
        "Enabling this overwrites existing exports with the same name. Leave it off to skip completed files. Watch mode always skips existing outputs.",
    )
    q.colors = colors = ttk.Frame(p)
    colors.pack(fill="x")
    section(colors, "EXR COLOR  /  OCIO")
    f = row(colors)
    config = ttk.Entry(f, textvariable=a.config_path, state="readonly", width=12)
    config.pack(side="left", expand=True, fill="x")
    help_for(
        config,
        "OpenColorIO configuration",
        "Controls EXR previews, converted images and EXR-to-video color. The stitched EXR keeps its original color values. Both tabs share this setting.",
    )
    button(f, "Open", a.choose_config, padx=4)
    button(f, "ACES", lambda: a.load_config("ACES 2.0 CG (built-in)"))
    src = field(
        colors,
        "Input",
        a.source_space,
        [" "],
        tip="Select the color space used to render the source EXRs. Choose ACEScg only if that matches your render settings.",
    )
    dst = field(
        colors,
        "Output",
        a.destination_space,
        [" "],
        tip="Select the color space for converted files and previews. The built-in ACES configuration defaults to sRGB display output.",
    )
    # Both tabs edit the same OCIO settings. Keep all four menus in sync
    # when a different color configuration is loaded.
    a.color_menus.extend([src, dst])
    section(p, "FOLDER INPUTS")
    field(
        p,
        "Ignore text",
        a.batch_exclude,
        tip="Skip filenames containing this text when scanning folders. For example, enter _Top to exclude overhead views. Matching ignores case. Press F5 to refresh.",
    )
    q.watchrow = row(p)
    q.watchbtn = button(q.watchrow, "Watch folder…", q.toggle)
    q.watchlabel = ttk.Label(q.watchrow, text="", style="Muted.TLabel")
    q.watchlabel.pack(side="left", padx=5)
    if not video:
        button(p, "Create review PDF…", q.pdf, pady=4)
    # Scrolling through the inspector must leave the selected values alone.
    for combo in (w for w in descend(p) if isinstance(w, ttk.Combobox)):
        combo.bind("<MouseWheel>", lambda e: (wheel(e), "break")[1], add="+")
    q.next_section = p.winfo_children()[p.winfo_children().index(colors) + 1]


def descend(parent):
    for child in parent.winfo_children():
        yield child
        yield from descend(child)


def layout(q, panel):
    from tkinterdnd2 import DND_FILES

    from preview import Monitor

    footer = ttk.Frame(panel, padding=(15, 8, 15, 13))
    footer.pack(side="bottom", fill="x")
    ttk.Separator(panel).pack(side="bottom", fill="x")
    right = ttk.Frame(panel)
    right.pack(side="right", fill="y", pady=4)
    ttk.Separator(panel, orient="vertical").pack(side="right", fill="y")
    main = ttk.Frame(panel, padding=(15, 12, 15, 9))
    main.pack(fill="both", expand=True)
    main.columnconfigure(0, weight=1)
    main.rowconfigure(1, weight=4, minsize=100)
    main.rowconfigure(3, weight=5, minsize=105)
    head = ttk.Frame(main)
    head.grid(row=0, column=0, sticky="ew", pady=(0, 7))
    ttk.Label(head, text="Panorama", style="Section.TLabel").pack(side="left")
    q.dimensions = ttk.Label(head, style="Muted.TLabel")
    q.dimensions.pack(side="left", padx=12)
    button(head, "Expand  ↗", q.open_preview, "Quiet.TButton", "right")
    q.preview_check = ttk.Checkbutton(
        head, text="Auto preview", variable=q.app.auto_preview, command=q.preview_toggled
    )
    q.preview_check.pack(side="right", padx=8)
    help_for(
        q.preview_check,
        "Auto preview",
        "Load thumbnails in the background when you select one job. Movies use the first frame. Turn this off for both tabs to skip automatic decoding. Expand still works on demand.",
    )
    q.monitor = Monitor(main, q)
    q.monitor.canvas.grid(row=1, column=0, sticky="nsew")
    q.monitor.canvas.drop_target_register(DND_FILES)
    q.monitor.canvas.dnd_bind("<<Drop>>", q.drop)
    tools = ttk.Frame(main)
    tools.grid(row=2, column=0, sticky="ew", pady=(12, 8))
    ttk.Label(tools, text="Queue", style="Section.TLabel").pack(side="left")
    q.total = ttk.Label(tools, style="Muted.TLabel")
    q.total.pack(side="left", padx=(8, 0))
    menu = tk.Menu(
        tools, tearoff=False, bg=PANEL, fg=TEXT, activebackground="#24454a", activeforeground=ACCENT
    )
    for label, command in [
        ("Undo last grouping    Ctrl+Z", q.undo_join),
        ("Auto-group selected", q.regroup_selected),
        ("Add subfolders", q.subfolders),
        ("Paste paths", q.paste),
        ("Refresh", q.refresh),
        ("Move up", lambda: q.move(-1)),
        ("Move down", lambda: q.move(1)),
        ("Clear inputs", q.clear),
    ]:
        menu.add_command(label=label, command=command)
    more = button(
        tools,
        "More ▾",
        lambda: menu.tk_popup(more.winfo_rootx(), more.winfo_rooty() + more.winfo_height()),
        "Quiet.TButton",
        "right",
    )
    button(tools, "Remove", q.remove, "Quiet.TButton", "right", padx=3)
    q.join_btn = button(tools, "Join", q.join_selected, "Quiet.TButton", "right")
    button(tools, "Add folder", q.folder, side="right", padx=5)
    button(tools, "+  Add files", q.pick, "Action.TButton", "right")
    body = ttk.Frame(main)
    body.grid(row=3, column=0, sticky="nsew")
    t = q.tree = ttk.Treeview(body, columns=("source",), height=3)
    t.heading("#0", text="  SHOT / FRAME", anchor="w")
    t.heading("source", text="  INPUTS / STATUS", anchor="w")
    t.column("#0", width=195, minwidth=100)
    t.column("source", width=230, minwidth=120)
    bar = ttk.Scrollbar(body, command=t.yview)
    bar.pack(side="right", fill="y")
    t.config(yscrollcommand=bar.set)
    t.pack(side="left", fill="both", expand=True)
    t.tag_configure("warning", foreground="#ffc283")
    t.tag_configure("dim", foreground=DIM)
    t.drop_target_register(DND_FILES)
    t.dnd_bind("<<Drop>>", q.drop)
    q.install_grouping()
    t.bind("<<TreeviewSelect>>", q.changed)
    # The tree's disclosure arrow expands a job without opening a separate
    # full-resolution window or decoding an entire folder.
    t.bind(
        "<Double-1>",
        lambda e: (
            q.open_preview()
            if q.job_row(t.identify_row(e.y)) and "indicator" not in t.identify_element(e.x, e.y)
            else None
        ),
    )
    t.bind("<Delete>", lambda e: q.remove())
    inspector(q, right)
    top = row(footer, 2)
    q.timing = ttk.Label(top, style="Muted.TLabel")
    q.timing.pack(side="right")
    ttk.Label(top, textvariable=q.owner.status, width=35).pack(side="left", fill="x", expand=True)
    q.bar = ttk.Progressbar(footer)
    q.bar.pack(fill="x", pady=(6, 10))
    controls = row(footer, 0)
    q.go = button(controls, "Run queue  ▶", q.run, "Primary.TButton", side="right")
    q.check = button(controls, "Preflight", q.preflight, "Action.TButton", side="right", padx=7)
    q.stop_btn = button(controls, "Stop", q.cancel, side="right", padx=(6, 0))
    q.pause_btn = button(controls, "Pause", q.pause, side="right")
    q.retry_btn = button(controls, "Retry failed", q.retry, side="right", padx=6)
    button(controls, "View report", q.results)
    q.storage = ttk.Label(controls, style="Muted.TLabel", width=20)
    q.storage.pack(side="left", fill="x", expand=True, padx=10)
