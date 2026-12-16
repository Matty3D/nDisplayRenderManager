"""Edit stitch membership in the queue without changing any files on disk."""

from pathlib import Path

from planning import MOV, VIEWS, apply_orders, describe, group_inputs, manual
from viewports import viewport


def manual_key(target, paths, options):
    """Keep the target's destination and shot even if a different tile is moved first."""
    key, files = target
    folder = key[0] if key else files[0].parent
    name = describe(key, files, options)[0]
    scheme = key[3].removeprefix("manual:") if key else "unknown"
    frame = key[2] if key else None
    if options.source == VIEWS:
        # Different explicit frame numbers describe different moments in time.
        # A file without a frame can still be attached to a known frame.
        frames = {v.frame for p in paths if (v := viewport(p)) and v.frame is not None}
        if len({int(n) for n in frames}) > 1:
            raise ValueError("Choose files from the same frame to join a stitch.")
        if frame is None and frames:
            frame = max(frames, key=len)
        if frame is None and options.sequence:
            # A shared trailing number in differently named EXRs can identify
            # a frame once the operator has explicitly joined those views.
            views = [viewport(p) for p in paths]
            if (
                all(v and v.scheme == "number" for v in views)
                and len({v.index for v in views}) == 1
            ):
                frame = str(views[0].index)
                name = views[0].name or name
    return folder, name, frame, "manual:" + scheme


class GroupEditing:
    """Input events and reversible edits shared by the image and movie queues."""

    def install_grouping(self):
        self.rows = {}
        self.drag_start = None
        self.hovered = ""
        self.undo_groups = None
        self.reveal_key = None
        t = self.tree
        t.tag_configure("manual", foreground="#5ce0c4")
        t.tag_configure("join_target", background="#245451", foreground="#ffffff")
        t.bind("<ButtonPress-1>", self.begin_drag)
        t.bind("<B1-Motion>", self.drag_over)
        t.bind("<ButtonRelease-1>", self.end_drag)
        t.bind("<Escape>", lambda _: self.cancel_drag())
        t.bind("<Control-g>", lambda _: self.join_selected())
        t.bind("<Control-z>", lambda _: self.undo_join())
        t.bind("<<TreeviewOpen>>", self.expand_files)
        t.dnd_bind("<<DropPosition>>", self.external_hover)
        t.dnd_bind("<<DropLeave>>", lambda _: self.highlight(""))

    def can_join(self):
        return self.active in (MOV, VIEWS) and not (
            self.busy or self.indexing or self.incoming or self.watch
        )

    def job_row(self, item):
        if item in self.rows:
            return item
        if item and self.tree.exists(item):
            parent = self.tree.parent(item)
            if parent in self.rows:
                return parent
        return ""

    def paths_for(self, item):
        row = self.job_row(item)
        if not row:
            return []
        files = self.rows[row][1]
        return files if item == row else [files[self.tree.index(item)]]

    def expand_files(self, event=None):
        # Folder scans may contain thousands of frames. Populate their file
        # rows only when opened. No images are read or decoded here.
        row = self.tree.focus()
        if row in self.rows and self.tree.exists("pending-" + row):
            self.tree.delete("pending-" + row)
            self.insert_files(row, self.rows[row][1])

    def insert_files(self, row, paths):
        for i, path in enumerate(paths):
            self.tree.insert(
                row, "end", f"f{row}_{i}", text=path.name, values=(str(path.parent),), tags=("dim",)
            )

    def highlight(self, item):
        t = self.tree
        row = self.job_row(item)
        if (
            row
            and item != row
            and (
                not self.rows[row][0]
                or (self.drag_start and self.job_row(self.drag_start[2]) == row)
            )
        ):
            row = item
        if row == self.hovered:
            return "copy"
        if self.hovered and t.exists(self.hovered):
            tags = t.item(self.hovered, "tags")
            t.item(self.hovered, tags=tuple(tag for tag in tags if tag != "join_target"))
        self.hovered = row
        if row:
            t.item(row, tags=("join_target", *t.item(row, "tags")))
        return "copy"

    def begin_drag(self, event):
        self.drag_start = None
        t = self.tree
        if not self.can_join() or "indicator" in t.identify_element(event.x, event.y):
            return
        item = t.identify_row(event.y)
        if self.job_row(item):
            selected = t.selection()
            sources = selected if item in selected else (item,)
            self.drag_start = (event.x, event.y, item, sources)

    def drag_over(self, event):
        if not self.drag_start:
            return
        x, y, source, _ = self.drag_start
        if abs(x - event.x) + abs(y - event.y) < 6:
            return "break"
        t = self.tree
        if event.y < 16 or event.y > t.winfo_height() - 12:
            t.yview_scroll(-1 if event.y < 16 else 1, "units")
        target = t.identify_row(event.y)
        self.highlight(target if source != target else "")
        return "break"

    def cancel_drag(self):
        self.drag_start = None
        self.highlight("")

    def end_drag(self, event):
        if not self.drag_start:
            return
        x, y, source, sources = self.drag_start
        self.cancel_drag()
        if not self.can_join() or abs(x - event.x) + abs(y - event.y) < 6:
            return
        t = self.tree
        if not (0 <= event.x < t.winfo_width() and 0 <= event.y < t.winfo_height()):
            return
        target = t.identify_row(event.y)
        row = self.job_row(target)
        if not row or target == source:
            return
        key, files = self.rows[row]
        if row == self.job_row(source) and key and len(sources) == 1:
            if source == row or target == row:
                return
            if not describe(key, files, self.options(False))[1]:
                # Within an existing stitch, dragging one tile moves it to
                # the destination position, just like dragging a thumbnail.
                order = files[:]
                order.insert(t.index(target), order.pop(t.index(source)))
                t.focus(source)
                self.reorder(order)
                return
        paths = [p for item in sources for p in self.paths_for(item)]
        self.join_into(target, paths)

    def external_target(self, event):
        if event.widget is not self.tree or not self.can_join():
            return ""
        y = event.y_root - self.tree.winfo_rooty()
        item = self.tree.identify_row(y)
        return item if self.job_row(item) else ""

    def external_hover(self, event):
        return self.highlight(self.external_target(event))

    def drop(self, event):
        paths = self.tree.tk.splitlist(event.data)
        target = self.external_target(event)
        self.highlight("")
        # Dropping a folder or dropping onto empty space keeps automatic import.
        if target and paths and all(Path(p).suffix.lower() == self.ext for p in paths):
            self.add(paths, target=target)
        else:
            self.add(paths)
        return "copy"

    def join_into(self, item, incoming):
        row = self.job_row(item)
        if not row or not self.can_join():
            return
        key, files = self.rows[row]
        # An unmatched row may contain unrelated files. Dropping onto one
        # child chooses just that file, while the parent chooses the whole row.
        target = files if key or item == row else self.paths_for(item)
        paths = list(dict.fromkeys([*target, *incoming]))
        if len(paths) == len(target) and manual(key):
            return
        self.make_group((key, target), paths)

    def join_selected(self):
        if not self.can_join():
            self.owner.status.set(
                "Choose a viewport source and stop any active run or watch first."
            )
            return
        items = [i for i in self.tree.selection() if self.job_row(i)]
        paths = list(dict.fromkeys(p for i in items for p in self.paths_for(i)))
        if len(paths) < 2:
            self.owner.status.set(
                "Select at least two files or jobs with Ctrl or Shift, then click Join."
            )
            return
        key, _ = self.rows[self.job_row(items[0])]
        self.make_group((key, self.paths_for(items[0])), paths)

    def make_group(self, target, paths):
        if len(paths) < 2 or not self.can_join():
            return
        try:
            key = manual_key(target, paths, self.options(False))
        except ValueError as exc:
            self.owner.status.set(str(exc))
            return
        # Move references only. A folder scan omits these paths until the
        # manual row is released. A partially moved source retains its other files.
        moved = set(paths)
        before = {k: list(v) for k, v in self.groups.items()}
        remaining = {}
        for k, files in self.groups.items():
            keep = [p for p in files if p not in moved]
            if keep:
                remaining[k] = keep
        folder, name, frame, scheme = key
        # When only part of the target set is selected, its untouched files
        # still have the original output name. Give the new job its own name.
        original = target[0]
        if (
            original
            and not manual(original)
            and any(
                k == original and any(p not in moved for p in files)
                for k, files in self.rows.values()
            )
        ):
            name += "_manual"
            key = folder, name, frame, scheme
        suffix = 2
        while key in remaining:
            key = folder, f"{name}_{suffix}", frame, scheme
            suffix += 1
        self.undo_groups = before
        self.groups = {key: list(paths), **remaining}
        self.reveal_key = key
        self.refresh()

    def undo_join(self):
        if not self.can_join() or self.undo_groups is None:
            self.owner.status.set("No recent grouping change to undo.")
            return
        self.groups, self.undo_groups = self.undo_groups, None
        self.refresh()

    def regroup_selected(self):
        if not self.can_join():
            return
        keys = {
            self.rows[row][0]
            for item in self.tree.selection()
            if (row := self.job_row(item)) and manual(self.rows[row][0])
        }
        if not keys:
            self.owner.status.set("Select a manual job to restore automatic grouping.")
            return
        self.undo_groups = {k: list(v) for k, v in self.groups.items()}
        loose = [p for key in keys for p in self.groups.pop(key) if p.parent not in self.folders]
        group_inputs(self.groups, loose, self.active)
        apply_orders(self.groups, self.orders)
        self.refresh()
