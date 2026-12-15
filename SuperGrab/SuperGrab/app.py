"""SuperGrab - background downloader. Run: python app.py (instant)  |  SETUP.bat builds the .exe"""
import os, re, sys, threading, tkinter as tk
from tkinter import filedialog, messagebox, ttk
import server
import themes
import update
import version
from icon import make_icon
from popup import Popup

BACKGROUND = "--background" in sys.argv
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
HIST_CHOICES = {"Never delete": 0, "After 1 day": 1, "After 7 days": 7, "After 30 days": 30}
SPIN = "|/-\\"


def autostart_enabled():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, "SuperGrab")
            return True
    except Exception:
        return False


def set_autostart(on):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, "SuperGrab", 0, winreg.REG_SZ, f'"{sys.executable}" --background')
            else:
                winreg.DeleteValue(k, "SuperGrab")
    except Exception:
        pass


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.cfg = themes.load_settings()
        server.apply_settings(self.cfg)
        server.load_history()
        server.cleanup_history(self.cfg["history_days"])
        self.title("SuperGrab Downloader " + version.VERSION)
        self.geometry("860x520")
        self.minsize(680, 400)
        self.tray, self.popup, self.frame, self.settings_win = None, None, 0, None
        self.upd_msg, self.toast = None, None
        self.clip_on = tk.BooleanVar(value=True)
        try:
            self.iconphoto(True, tk.PhotoImage(data=_png_b64()))
        except Exception:
            pass
        self.apply_theme()
        self.protocol("WM_DELETE_WINDOW", self.hide)
        self.last_clip = self._clip()
        server.DONE_HOOKS.append(self.on_done)
        self.after(500, self.refresh)
        self.after(700, self.poll_clip)
        self.after(3600000, self.hourly)
        self._start_tray()
        if self.cfg.get("auto_update") and self.cfg.get("update_url"):
            self.after(6000, lambda: self.check_updates(False))
        if BACKGROUND and self.tray:
            self.withdraw()

    # ---------------- theme (live)
    def apply_theme(self):
        self.c = themes.theme(self.cfg["theme"])
        c = self.c
        self.configure(bg=c["bg"])
        self.attributes("-alpha", c["alpha"])
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure("Treeview", background=c["panel"], fieldbackground=c["panel"], foreground=c["fg"],
                     rowheight=30, borderwidth=0, font=("Segoe UI", 10))
        st.configure("Treeview.Heading", background=c["field"], foreground=c["muted"], borderwidth=0,
                     font=("Segoe UI", 9, "bold"))
        st.map("Treeview", background=[("selected", c["sel"])], foreground=[("selected", c["fg"])])
        st.configure("TCombobox", fieldbackground=c["field"], background=c["field"], foreground=c["fg"],
                     arrowcolor=c["fg"], bordercolor=c["border"])
        st.map("TCombobox", fieldbackground=[("readonly", c["field"])], foreground=[("readonly", c["fg"])])
        self.option_add("*TCombobox*Listbox.background", c["field"])
        self.option_add("*TCombobox*Listbox.foreground", c["fg"])
        for w in self.winfo_children():
            w.destroy()
        self._build()

    def _btn(self, parent, text, cmd, accent=False):
        c = self.c
        return tk.Button(parent, text=text, command=cmd, relief="flat", bd=0, cursor="hand2",
                         bg=c["acc"] if accent else c["field"], fg=c["on_acc"] if accent else c["fg"],
                         activebackground=c["acc_hover"] if accent else c["border"], activeforeground=c["fg"],
                         font=("Segoe UI", 10, "bold"), padx=14, pady=7)

    def _check(self, parent, text, var):
        c = self.c
        return tk.Checkbutton(parent, text=text, variable=var, bg=parent["bg"], fg=c["fg"], selectcolor=c["field"],
                              activebackground=parent["bg"], activeforeground=c["acc"], font=("Segoe UI", 9))

    def _build(self):
        c = self.c
        top = tk.Frame(self, bg=c["bg"])
        top.pack(fill="x", padx=16, pady=(16, 6))
        tk.Label(top, text="SuperGrab", bg=c["bg"], fg=c["fg"], font=("Segoe UI", 18, "bold")).pack(side="left")
        tk.Label(top, text="v" + version.VERSION, bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9)).pack(side="left", padx=8, pady=(8, 0))
        self._btn(top, "Settings", self.open_settings).pack(side="right")
        tk.Label(top, text="●  running in background  ", bg=c["bg"], fg=c["acc"],
                 font=("Segoe UI", 9)).pack(side="right")

        row = tk.Frame(self, bg=c["bg"])
        row.pack(fill="x", padx=16, pady=6)
        self.url = tk.Entry(row, bg=c["field"], fg=c["fg"], insertbackground=c["fg"], relief="flat",
                            font=("Segoe UI", 11), highlightthickness=1, highlightbackground=c["border"],
                            highlightcolor=c["acc"])
        self.url.pack(side="left", fill="x", expand=True, ipady=7)
        self.url.bind("<Return>", lambda e: self.add())
        self._btn(row, "Open popup", self.add, True).pack(side="left", padx=(8, 0))

        tk.Label(self, text="Just COPY any video link (Ctrl+C) in any browser - the download popup opens by itself.",
                 bg=c["bg"], fg=c["acc"], font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=16)
        self._check(self, "Popup when I copy a link", self.clip_on).pack(anchor="w", padx=12)

        cols = ("title", "kind", "status", "progress", "speed")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", selectmode="browse")
        for col, w, t in (("title", 360, "Name"), ("kind", 70, "Type"), ("status", 110, "Status"),
                          ("progress", 80, "Progress"), ("speed", 90, "Speed")):
            self.tree.heading(col, text=t)
            self.tree.column(col, width=w, anchor="w")
        self.tree.pack(fill="both", expand=True, padx=16, pady=10)
        self.tree.bind("<Double-1>", lambda e: self.open_sel())

        bar = tk.Frame(self, bg=c["bg"])
        bar.pack(fill="x", padx=16, pady=(0, 14))
        self._btn(bar, "Open folder", lambda: server.open_folder()).pack(side="left")
        self._btn(bar, "Delete selected", self.delete_sel).pack(side="left", padx=8)
        self._btn(bar, "Clear history", self.clear_hist).pack(side="left")
        self._btn(bar, "Check for updates", lambda: self.check_updates(True)).pack(side="right")
        self.msg = tk.Label(bar, text="", bg=c["bg"], fg=c["err"], font=("Segoe UI", 9))
        self.msg.pack(side="left", padx=12)

    # ---------------- actions
    def add(self):
        u = self.url.get().strip()
        if not re.fullmatch(r"https?://\S+", u):
            self.msg.config(text="Paste a valid link starting with http")
            return
        self.msg.config(text="")
        self.url.delete(0, "end")
        self.show_popup(u)

    def show_popup(self, u):
        try:
            if self.popup is not None and self.popup.winfo_exists():
                self.popup.destroy()
        except Exception:
            pass
        try:
            self.popup = Popup(self, u, self.c, self.cfg)
        except Exception:
            self.popup = None

    def open_sel(self):
        sel = self.tree.selection()
        if sel:
            server.open_folder(server.JOBS.get(sel[0], {}).get("path"))

    def delete_sel(self):
        sel = self.tree.selection()
        if not sel:
            self.msg.config(text="Click a row first")
            return
        ans = messagebox.askyesnocancel("Delete", "Also delete the downloaded file from your PC?\n\n"
                                        "Yes = delete file + history   No = history only", parent=self)
        if ans is not None:
            server.delete_job(sel[0], bool(ans))

    def clear_hist(self):
        if messagebox.askyesno("Clear history", "Clear all history?\n(Downloaded files are kept.)", parent=self):
            server.clear_history()

    # ---------------- auto update
    def notify(self, title, text):
        if self.cfg.get("notify") and self.tray:
            try:
                self.tray.notify(text, title)
            except Exception:
                pass

    def check_updates(self, manual):
        if not self.cfg.get("update_url"):
            if manual:
                self.msg.config(text="Set the Update link in Settings first")
            return
        if manual:
            self.msg.config(text="Checking for updates...", fg=self.c["muted"])
        threading.Thread(target=self._upd_worker, args=(manual,), daemon=True).start()

    def _upd_worker(self, manual):  # background thread
        try:
            info = update.check(self.cfg["update_url"])
            if not info:
                self.upd_msg = ("latest",) if manual else None
                return
            self.notify("New version " + info["version"], "Downloading the update in the background...")
            update.download(info)
            self.notify("Update ready", "Version " + info["version"] + " is ready. Click Update Now.")
            self.upd_msg = ("ready", info)
        except Exception as e:
            self.upd_msg = ("error", str(e)[:140]) if manual else None

    def _handle_upd(self):
        m, self.upd_msg = self.upd_msg, None
        if not m:
            return
        if m[0] == "latest":
            self.msg.config(text="You have the latest version", fg=self.c["acc"])
        elif m[0] == "error":
            self.msg.config(text="Update: " + m[1], fg=self.c["err"])
        elif m[0] == "ready":
            self.show_toast(m[1])

    def show_toast(self, info):
        c = self.c
        try:
            if self.toast is not None and self.toast.winfo_exists():
                self.toast.destroy()
        except Exception:
            pass
        t = self.toast = tk.Toplevel(self)
        t.title("SuperGrab update")
        t.configure(bg=c["bg"])
        t.attributes("-topmost", True)
        t.attributes("-alpha", c["alpha"])
        t.resizable(False, False)
        box = tk.Frame(t, bg=c["bg"])
        box.pack(padx=18, pady=16)
        tk.Label(box, text="New version " + info["version"] + " is ready", bg=c["bg"], fg=c["acc"],
                 font=("Segoe UI", 13, "bold")).pack(anchor="w")
        tk.Label(box, text=(info.get("notes") or "Improvements and fixes.")[:200], bg=c["bg"], fg=c["fg"],
                 wraplength=320, justify="left", font=("Segoe UI", 10)).pack(anchor="w", pady=(6, 12))
        row = tk.Frame(box, bg=c["bg"])
        row.pack(fill="x")
        self._btn(row, "Update Now", self.do_update, True).pack(side="left", expand=True, fill="x")
        self._btn(row, "Later", t.destroy).pack(side="left", padx=(8, 0))
        t.update_idletasks()
        t.geometry("+%d+%d" % (t.winfo_screenwidth() - t.winfo_reqwidth() - 20,
                                 t.winfo_screenheight() - t.winfo_reqheight() - 80))

    def do_update(self):
        try:
            update.install()
        except Exception as e:
            self.msg.config(text="Update failed: " + str(e)[:100], fg=self.c["err"])
            return
        update.restart()

    def hourly(self):
        server.cleanup_history(self.cfg["history_days"])
        self.after(3600000, self.hourly)

    # ---------------- clipboard popup
    def _clip(self):
        try:
            return (self.clipboard_get() or "").strip()
        except tk.TclError:
            return ""

    def poll_clip(self):
        t = self._clip()
        if t and t != self.last_clip:
            self.last_clip = t
            if self.clip_on.get() and len(t) < 2000 and re.fullmatch(r"https?://\S+", t):
                self.show_popup(t)
        self.after(700, self.poll_clip)

    # ---------------- live list + notifications
    def refresh(self):
        self.frame += 1
        self._handle_upd()
        try:
            jobs = sorted(server.JOBS.values(), key=lambda j: -j["created"])[:80]
            ids = {j["id"] for j in jobs}
            present = set(self.tree.get_children())
            for gone in present - ids:
                self.tree.delete(gone)
            for j in jobs:
                s = j["status"]
                label = {"done": "Complete", "error": "Error", "processing": "Processing",
                         "downloading": "Downloading", "queued": "Starting"}.get(s, s)
                if s in ("downloading", "processing", "queued"):
                    label += " " + SPIN[self.frame % 4]
                title = j["title"] if s != "error" else (j["error"] or "Error")
                vals = (title[:80], j["kind"].title(), label, f'{j["percent"]:.0f}%', j["speed"])
                if j["id"] in present:
                    self.tree.item(j["id"], values=vals)
                else:
                    self.tree.insert("", "end", iid=j["id"], values=vals)
        except tk.TclError:
            pass
        self.after(350, self.refresh)

    def on_done(self, job):  # runs in a worker thread
        if not self.cfg.get("notify") or not self.tray:
            return
        try:
            if job["status"] == "done":
                self.tray.notify(os.path.basename(job.get("path") or job["title"]), "Download complete")
            else:
                self.tray.notify((job.get("error") or "Download failed")[:120], "Download failed")
        except Exception:
            pass

    # ---------------- settings window
    def open_settings(self):
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.lift()
            return
        c = self.c
        w = self.settings_win = tk.Toplevel(self)
        w.title("SuperGrab Settings")
        w.configure(bg=c["bg"])
        w.geometry("460x600")
        w.attributes("-alpha", c["alpha"])
        w.attributes("-topmost", True)
        body = tk.Frame(w, bg=c["bg"])
        body.pack(fill="both", expand=True, padx=18, pady=16)

        def lab(t):
            tk.Label(body, text=t, bg=c["bg"], fg=c["muted"], anchor="w", font=("Segoe UI", 9)).pack(fill="x", pady=(10, 2))

        theme_v, notify_v = tk.StringVar(value=self.cfg["theme"]), tk.BooleanVar(value=self.cfg["notify"])
        anim_v = tk.BooleanVar(value=self.cfg["animations"])
        hist_v = tk.StringVar(value=next((k for k, v in HIST_CHOICES.items() if v == self.cfg["history_days"]), "After 7 days"))
        dir_v = tk.StringVar(value=self.cfg["save_dir"] or str(server.DOWNLOAD_DIR))
        upd_v, auto_v = tk.StringVar(value=self.cfg["update_url"]), tk.BooleanVar(value=self.cfg["auto_update"])

        lab("Theme (changes instantly)")
        ttk.Combobox(body, textvariable=theme_v, values=themes.all_names(), state="readonly").pack(fill="x")
        self._check(body, "Notification when a download finishes", notify_v).pack(anchor="w", pady=(10, 0))
        self._check(body, "Animations", anim_v).pack(anchor="w")
        lab("Delete old history automatically")
        ttk.Combobox(body, textvariable=hist_v, values=list(HIST_CHOICES), state="readonly").pack(fill="x")
        lab("Save downloads in folder")
        fr = tk.Frame(body, bg=c["bg"])
        fr.pack(fill="x")
        tk.Entry(fr, textvariable=dir_v, bg=c["field"], fg=c["fg"], insertbackground=c["fg"],
                 relief="flat").pack(side="left", fill="x", expand=True, ipady=6)

        def browse():
            d = filedialog.askdirectory(parent=w)
            if d:
                dir_v.set(d)
        self._btn(fr, "Browse", browse).pack(side="left", padx=(6, 0))

        def edit_theme():
            p = themes.ensure_theme_file()
            try:
                os.startfile(str(p))
            except Exception:
                messagebox.showinfo("theme.json", f"Edit this file:\n{p}", parent=w)
        lab("Update link (update.json address)")
        tk.Entry(body, textvariable=upd_v, bg=c["field"], fg=c["fg"], insertbackground=c["fg"],
                 relief="flat").pack(fill="x", ipady=6)
        self._check(body, "Check for updates when SuperGrab starts", auto_v).pack(anchor="w", pady=(6, 0))
        lab("Make your own theme: edit colors, then press Save")
        self._btn(body, "Edit my theme (theme.json)", edit_theme).pack(anchor="w")

        def save():
            self.cfg.update(theme=theme_v.get(), notify=notify_v.get(), animations=anim_v.get(),
                            history_days=HIST_CHOICES.get(hist_v.get(), 7),
                            update_url=upd_v.get().strip(), auto_update=auto_v.get())
            d = dir_v.get().strip()
            self.cfg["save_dir"] = "" if d == str(server.DOWNLOAD_DIR) and not self.cfg["save_dir"] else d
            themes.save_settings(self.cfg)
            server.apply_settings(self.cfg)
            server.cleanup_history(self.cfg["history_days"])
            w.destroy()
            self.apply_theme()
        self._btn(body, "Save and apply", save, True).pack(fill="x", pady=(22, 0))

    # ---------------- tray
    def _start_tray(self):
        try:
            import pystray
        except Exception:
            return

        def show(*_):
            self.after(0, self.show)

        def quit_(icon, *_):
            icon.stop()
            os._exit(0)

        def toggle(icon, item):
            set_autostart(not autostart_enabled())
        menu = pystray.Menu(
            pystray.MenuItem("Open SuperGrab", show, default=True),
            pystray.MenuItem("Open downloads folder", lambda *_: server.open_folder()),
            pystray.MenuItem("Start with Windows", toggle, checked=lambda item: autostart_enabled(),
                             visible=sys.platform.startswith("win")),
            pystray.MenuItem("Quit", quit_))
        self.tray = pystray.Icon("SuperGrab", make_icon(64), "SuperGrab (running)", menu)
        threading.Thread(target=self.tray.run, daemon=True).start()

    def hide(self):
        if self.tray:
            self.withdraw()
        else:
            os._exit(0)

    def show(self):
        self.deiconify()
        self.lift()
        self.focus_force()


def _png_b64():
    import base64, io
    b = io.BytesIO()
    make_icon(48).save(b, "PNG")
    return base64.b64encode(b.getvalue())


def main():
    _r = tk.Tk()
    _r.withdraw()
    try:
        server.run_server()
    except OSError:
        messagebox.showinfo("SuperGrab", "SuperGrab is already running (check the tray icon near the clock).")
        return
    if getattr(sys, "frozen", False) and not autostart_enabled() and not BACKGROUND:
        if messagebox.askyesno("SuperGrab", "Start SuperGrab automatically when Windows starts?\n"
                               "(Needed so the popup always works.)"):
            set_autostart(True)
    _r.destroy()
    App().mainloop()


if __name__ == "__main__":
    main()
