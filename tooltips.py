"""Shared hover and keyboard help for the main window."""

import sys
import tkinter as tk


def work_area(widget):
    """Use the work area of the monitor containing the control on Windows."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class MonitorInfo(ctypes.Structure):
            _fields_ = [
                ("size", wintypes.DWORD),
                ("screen", wintypes.RECT),
                ("work", wintypes.RECT),
                ("flags", wintypes.DWORD),
            ]

        api = ctypes.windll.user32
        api.MonitorFromWindow.restype = wintypes.HANDLE
        monitor = api.MonitorFromWindow(wintypes.HWND(widget.winfo_id()), 2)
        info = MonitorInfo()
        info.size = ctypes.sizeof(info)
        if monitor and api.GetMonitorInfoW(wintypes.HANDLE(monitor), ctypes.byref(info)):
            r = info.work
            return r.left, r.top, r.right, r.bottom
    return 0, 0, widget.winfo_screenwidth(), widget.winfo_screenheight()


class Tooltips:
    def __init__(self, root):
        self.root = root
        self.entries = {}
        self.pending = self.target = self.popup = None
        root.bind("<F1>", self.keyboard, add="+")
        for event in ("<KeyPress>", "<ButtonPress>", "<MouseWheel>", "<FocusOut>"):
            root.bind(event, self.hide, add="+")

    def attach(self, widget, title, body):
        self.entries[widget] = (title, body)
        widget.bind("<Enter>", self.enter, add="+")
        for event in ("<Leave>", "<Unmap>", "<ButtonPress>", "<MouseWheel>"):
            widget.bind(event, self.leave, add="+")
        return widget

    def enter(self, event):
        self.hide()
        if event.state & 0x700:  # Do not open help while dragging.
            return
        self.target = event.widget
        self.pending = self.root.after(550, self.show)

    def leave(self, event):
        if event.widget == self.target:
            self.hide()

    def keyboard(self, event):
        widget = event.widget if event.widget in self.entries else self.target
        if widget is not None:
            self.hide()
            self.target = widget
            self.show()
            return "break"

    def hide(self, event=None):
        if self.pending is not None:
            self.root.after_cancel(self.pending)
            self.pending = None
        if self.popup is not None:
            self.popup.destroy()
            self.popup = None
        self.target = None

    def show(self):
        self.pending = None
        widget = self.target
        if (
            not widget
            or not widget.winfo_viewable()
            or self.root.tk.call("grab", "current", widget)
        ):
            return
        title, body = self.entries[widget]
        # Some controls change meaning with the selected source. Resolve
        # their help text at display time so it matches the current choice.
        text = body() if callable(body) else body
        tip = self.popup = tk.Toplevel(self.root, bg="#476560", takefocus=False)
        tip.withdraw()
        tip.overrideredirect(True)
        if sys.platform == "win32":
            tip.attributes("-disabled", True)
        tip.attributes("-topmost", True)
        panel = tk.Frame(tip, bg="#202b33", padx=13, pady=10)
        panel.pack(padx=1, pady=1)
        tk.Label(
            panel, text=title, bg=panel["bg"], fg="#72e6cb", font=("Segoe UI", -13, "bold")
        ).pack(anchor="w")
        tk.Label(
            panel,
            text=text,
            bg=panel["bg"],
            fg="#eff5fc",
            wraplength=322,
            justify="left",
            font=("Segoe UI", -13),
        ).pack(anchor="w", pady=(3, 0))
        tip.update_idletasks()
        if self.popup is not tip:
            return
        left, top, right, bottom = work_area(widget)
        w, h = tip.winfo_reqwidth(), tip.winfo_reqheight()
        x = min(widget.winfo_rootx(), right - w - 8)
        y = widget.winfo_rooty() + widget.winfo_height() + 6
        if y + h > bottom - 8:
            y = widget.winfo_rooty() - h - 6
        tip.geometry(f"+{max(left + 8, x)}+{max(top + 8, y)}")
        tip.deiconify()


def help_for(widget, title, body):
    return widget.winfo_toplevel().tips.attach(widget, title, body)
