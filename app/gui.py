"""Comic Scraper app window. Run: python app/gui.py  (or use the installed Comic Scraper app)."""
import contextlib
import json
import os
import queue
import re
import sys
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import scraper
import readinglist
import mangadex
import weebcentral
import search
import updater
import share
import rules

APP_NAME = "Comic Scraper"
FROZEN = getattr(sys, "frozen", False)          # True when running as the installed .exe
CODE_DIR = os.path.dirname(os.path.abspath(__file__))
# icon lives next to the .exe when installed, or in ../assets when running from source
RESOURCE_DIR = getattr(sys, "_MEIPASS", os.path.join(os.path.dirname(CODE_DIR), "assets"))
SETTINGS_FILE = os.path.join(scraper.APP_DATA, "settings.json")
# where earlier versions saved it (copied over the first time)
OLD_SETTINGS_FILES = [os.path.join(CODE_DIR, "settings.json"),
                      os.path.join(os.path.dirname(CODE_DIR), "settings.json")]

DEFAULTS = {
    "start_url": "",
    "start_issue": "1",
    "end_issue": "1",
    "final_root": os.path.join(os.path.expanduser("~"), "Documents", "Comics"),
    "sub_path": "",
    "folder_name": "",
    "filename_prefix": "",
    "chrome_path": "",       # "" = find Chrome/Edge automatically
    "chrome_profile": "",    # "" = app data folder
    "rl_url": "",            # reading list: Comic Book Reading Orders or League of Comic Geeks link
    "rl_events": False,      # reading list: also add the events a reading order links to
    "rl_text": "",           # reading list: pasted text
    "rl_last": "",           # reading list: name of the last list loaded (reopened on start)
    "tab": "0",
    "files_per_folder": "100",   # split big downloads into subfolders of this many files; 0 = never
    "search_query": "",
    "search_sites": "Batcave,MangaDex,WeebCentral",
    "collection": "issues",      # Batcave: get "issues", "trades" (TPBs) or "both"
    "update_check": "1",         # look for a new version when the app starts
    "update_skip": "",           # a version you said to skip
    "share": "0",                # share the comics folder with phones on this Wi-Fi (Longbox)
}

INSTALLER_APP_ID = "{6B1E3F2A-8C4D-4E7B-9A51-2F0C7D9E4B13}"   # same AppId as installer/installer.iss


def app_version():
    """'1.2.3' for the installed app (read from Windows' list of installed programs, where the
    installer records it), the latest git tag when running from source, or 'dev'."""
    if FROZEN and os.name == "nt":
        try:
            import winreg
            key = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{INSTALLER_APP_ID}_is1"
            for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    with winreg.OpenKey(hive, key) as k:
                        return str(winreg.QueryValueEx(k, "DisplayVersion")[0])
                except OSError:
                    continue
        except Exception:
            pass
    if not FROZEN:
        try:
            import subprocess
            out = subprocess.run(["git", "describe", "--tags", "--always"], cwd=CODE_DIR,
                                 capture_output=True, text=True, timeout=5,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
            if out:
                # "v1.2.3-2-gabc123" -> "1.2.3+2" (2 commits after that release)
                m = re.match(r"v?(\d+\.\d[\w.]*?)(?:-(\d+)-g[0-9a-f]+)?$", out)
                if m:
                    return m.group(1) + (f"+{m.group(2)}" if m.group(2) else "")
                return f"dev ({out})"
        except Exception:
            pass
    return "dev"


APP_VERSION = app_version()

STATUS_TEXT = {"matched": "Matched", "confirmed": "Confirmed", "check": "Check this",
               "not found": "Not found", "upcoming": "Not out yet", "": "-"}


def load_settings():
    data = dict(DEFAULTS)
    for path in [SETTINGS_FILE] + OLD_SETTINGS_FILES:
        try:
            with open(path, encoding="utf-8") as f:
                data.update(json.load(f))
            break
        except (OSError, ValueError):
            continue
    return data


def save_settings(data):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except OSError:
        pass


class QueueWriter:
    """Sends everything the scraper prints to the log box."""
    def __init__(self, q):
        self.q = q

    def write(self, text):
        if text:
            self.q.put(text)

    def flush(self):
        pass


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} v{APP_VERSION}" if APP_VERSION[0].isdigit() else f"{APP_NAME} ({APP_VERSION})")
        try:
            self.iconbitmap(os.path.join(RESOURCE_DIR, "icon.ico"))
        except Exception:
            pass
        self.geometry("900x780")         # size used when you un-maximize it
        self.minsize(700, 600)
        try:
            self.state("zoomed")         # start maximized (full screen, title bar and taskbar still showing)
        except tk.TclError:
            self.attributes("-zoomed", True)   # same thing on Linux

        self.settings = load_settings()
        self.verbose = tk.BooleanVar(value=bool(self.settings.pop("verbose", False)))
        self.rl_events = tk.BooleanVar(value=bool(self.settings.pop("rl_events", False)))
        self.hide_chrome = tk.BooleanVar(value=bool(self.settings.pop("hide_chrome", True)))
        self.all_issues = tk.BooleanVar(value=bool(self.settings.pop("all_issues", False)))
        self.vars = {k: tk.StringVar(value=str(v)) for k, v in self.settings.items()}
        self.log_q = queue.Queue()
        self.ui_q = queue.Queue()          # work the background thread wants done on screen
        self.worker = None
        self.plan = None

        self._build()
        if self.vars["rl_last"].get():
            saved = readinglist.load_saved_plan(self.vars["rl_last"].get())
            if saved:
                self._show_plan(saved)
        self.after(100, self._drain_log)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        # site rules: the saved copy now, then the newest from GitHub
        rules.load_cached()
        self._show_notice()
        def fetch_rules():
            msg = rules.refresh()
            self.ui_q.put(lambda: (self._show_notice(), self._quiet_note(msg)))
        threading.Thread(target=fetch_rules, daemon=True).start()
        if self.vars["update_check"].get() == "1":
            self.after(3000, lambda: threading.Thread(target=self._auto_update_check, daemon=True).start())

    # =================================================================
    #  layout
    # =================================================================
    def _build(self):
        root = ttk.Frame(self, padding=12)
        root.pack(fill="both", expand=True)
        root.columnconfigure(0, weight=1)

        self.tabs = ttk.Notebook(root)
        self.tabs.grid(row=0, column=0, sticky="nsew")
        root.rowconfigure(0, weight=3)
        single = ttk.Frame(self.tabs, padding=10)
        rlist = ttk.Frame(self.tabs, padding=10)
        find = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(single, text="Single series")
        self.tabs.add(rlist, text="Reading list")
        self.tabs.add(find, text="Search")
        try:
            self.tabs.select(int(self.vars["tab"].get()))
        except (ValueError, tk.TclError):
            pass
        self._build_single(single)
        self._build_reading_list(rlist)
        self._build_search(find)

        # shared buttons
        btns = ttk.Frame(root)
        btns.grid(row=1, column=0, sticky="ew", pady=8)
        self.stop_btn = ttk.Button(btns, text="Stop", command=self._stop, state="disabled")
        self.stop_btn.pack(side="left")
        ttk.Button(btns, text="Open folder", command=self._open_folder).pack(side="left", padx=6)
        self.check_btn = ttk.Button(btns, text="Check the sites", command=self._check_sites)
        self.check_btn.pack(side="left")
        ttk.Button(btns, text="Settings", command=self._open_settings).pack(side="right")
        ttk.Label(btns, text=f"Version {APP_VERSION}", foreground="gray").pack(side="right", padx=(0, 12))
        ttk.Checkbutton(btns, text="Show details", variable=self.verbose,
                        command=self._set_verbose).pack(side="right", padx=10)

        # a message from the site rules on GitHub ("Batcave is down today"), when there is one
        self.notice = ttk.Label(root, text="", foreground="#c62828", wraplength=760, justify="left")
        self.notice.grid(row=4, column=0, sticky="ew", pady=(6, 0))

        # share the comics folder with Longbox on your phone, over Wi-Fi
        sh = ttk.Frame(root)
        sh.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.share = share.Share()
        self.share_on = tk.BooleanVar(value=False)
        ttk.Checkbutton(sh, text="Share with my phone (Wi-Fi)", variable=self.share_on,
                        command=self._toggle_share).pack(side="left")
        self.share_label = ttk.Label(sh, text="In Longbox: Get comics > Connect a library", foreground="gray")
        self.share_label.pack(side="left", padx=10)
        self.share_copy = ttk.Button(sh, text="Copy address", command=self._copy_share)
        if self.vars["share"].get() == "1":
            self.share_on.set(True)
            self.after(500, self._toggle_share)

        # log
        logf = ttk.LabelFrame(root, text="Progress", padding=6)
        logf.grid(row=2, column=0, sticky="nsew")
        root.rowconfigure(2, weight=2)
        self.log = tk.Text(logf, height=9, wrap="word", state="disabled",
                           bg="#1e1e1e", fg="#dcdcdc", insertbackground="#dcdcdc",
                           font=("Consolas", 10))
        sb = ttk.Scrollbar(logf, command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        self.log.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    def _save_folder_row(self, parent, row, pad):
        ttk.Label(parent, text="Save comics in").grid(row=row, column=0, sticky="w", **pad)
        ttk.Entry(parent, textvariable=self.vars["final_root"]).grid(row=row, column=1, columnspan=2,
                                                                      sticky="ew", **pad)
        ttk.Button(parent, text="Browse...", command=self._pick_root).grid(row=row, column=3, **pad)

    def _build_single(self, dl):
        pad = {"padx": 8, "pady": 4}
        dl.columnconfigure(1, weight=1)

        ttk.Label(dl, text="Series page or first issue").grid(row=0, column=0, sticky="nw", **pad)
        link = ttk.Frame(dl)
        link.grid(row=0, column=1, columnspan=3, sticky="ew", **pad)
        link.columnconfigure(0, weight=1)
        ttk.Entry(link, textvariable=self.vars["start_url"]).grid(row=0, column=0, sticky="ew")
        self.link_check = ttk.Label(link)
        self.link_check.grid(row=1, column=0, sticky="w", pady=(2, 0))
        self.vars["start_url"].trace_add("write", lambda *_: self._check_link())
        self._check_link()

        ttk.Label(dl, text="Get").grid(row=1, column=0, sticky="w", **pad)
        issues = ttk.Frame(dl)
        issues.grid(row=1, column=1, columnspan=3, sticky="w", **pad)
        for value, text in (("issues", "Issues"), ("trades", "Trades (TPBs)"), ("both", "Both")):
            ttk.Radiobutton(issues, text=text, value=value, variable=self.vars["collection"],
                            command=self._toggle_all).pack(side="left", padx=(0, 10))
        self.range_label = ttk.Label(issues, text="   Issues")
        self.range_label.pack(side="left", padx=(6, 6))
        self.range_boxes = [
            ttk.Spinbox(issues, from_=1, to=9999, width=6, textvariable=self.vars["start_issue"]),
            ttk.Label(issues, text="  to  "),
            ttk.Spinbox(issues, from_=1, to=9999, width=6, textvariable=self.vars["end_issue"])]
        for w in self.range_boxes:
            w.pack(side="left")
        self.all_box = ttk.Checkbutton(issues, text="Get every one (ignores the numbers)",
                                       variable=self.all_issues, command=self._toggle_all)
        self.all_box.pack(side="left", padx=(16, 0))
        self._toggle_all()

        # each label sits on the same row as its own box; folders go Save in \ Group \ Comic name
        ttk.Label(dl, text="Group folder (optional)").grid(row=2, column=0, sticky="w", **pad)
        ttk.Entry(dl, textvariable=self.vars["sub_path"]).grid(row=2, column=1, columnspan=3, sticky="ew", **pad)
        
        ttk.Label(dl, text="Comic name (folder)").grid(row=3, column=0, sticky="w", **pad)
        ttk.Entry(dl, textvariable=self.vars["folder_name"]).grid(row=3, column=1, columnspan=3, sticky="ew", **pad)

        ttk.Label(dl, text="File name prefix (optional)").grid(row=4, column=0, sticky="w", **pad)
        ttk.Entry(dl, textvariable=self.vars["filename_prefix"]).grid(row=4, column=1, columnspan=3, sticky="ew", **pad)

        self._save_folder_row(dl, 5, pad)

        self.preview = ttk.Label(dl, foreground="gray")
        self.preview.grid(row=6, column=0, columnspan=4, sticky="w", **pad)
        for k in ("final_root", "sub_path", "folder_name", "filename_prefix", "start_issue", "end_issue", "collection"):
            self.vars[k].trace_add("write", lambda *_: self._update_preview())
        self._update_preview()

        self.start_btn = ttk.Button(dl, text="Start", command=self._start)
        self.start_btn.grid(row=7, column=0, sticky="w", padx=8, pady=(10, 0))

    def _build_reading_list(self, f):
        pad = {"padx": 8, "pady": 4}
        f.columnconfigure(1, weight=1)

        ttk.Label(f, text="Reading list link").grid(row=0, column=0, sticky="w", **pad)
        ttk.Entry(f, textvariable=self.vars["rl_url"]).grid(row=0, column=1, columnspan=3, sticky="ew", **pad)
        ttk.Label(f, foreground="gray", text="From comicbookreadingorders.com or leagueofcomicgeeks.com").grid(
            row=1, column=1, columnspan=3, sticky="w", padx=8)
        ttk.Checkbutton(f, text="Add linked events (Comic Book Reading Orders pages that say 'Read Infinity here')",
                        variable=self.rl_events).grid(row=2, column=1, columnspan=3, sticky="w", **pad)

        self.rl_text_shown = tk.BooleanVar(value=bool(self.vars["rl_text"].get().strip()))
        other = ttk.Frame(f)
        other.grid(row=3, column=1, columnspan=3, sticky="w", **pad)
        ttk.Checkbutton(other, text="Or paste a list instead (lines like: Superman #1-176, #0, Annual #1-12, or JSON)",
                        variable=self.rl_text_shown, command=self._toggle_rl_text).pack(side="left")
        self.rl_json_btn = ttk.Button(other, text="Open JSON file...", command=self._rl_open_json)
        self.rl_json_btn.pack(side="left", padx=(12, 0))
        self.rl_text = tk.Text(f, height=5, wrap="word", font=("Consolas", 9))
        self.rl_text.insert("1.0", self.vars["rl_text"].get())
        self.rl_text_row = 4
        self._toggle_rl_text()

        self._save_folder_row(f, 5, pad)

        btns = ttk.Frame(f)
        btns.grid(row=6, column=0, columnspan=4, sticky="w", padx=8, pady=(6, 4))
        self.rl_load_btn = ttk.Button(btns, text="1. Load list", command=self._rl_load)
        self.rl_load_btn.pack(side="left")
        self.rl_find_btn = ttk.Button(btns, text="2. Find on Batcave", command=self._rl_find, state="disabled")
        self.rl_find_btn.pack(side="left", padx=6)
        self.rl_dl_btn = ttk.Button(btns, text="3. Download all", command=self._rl_download, state="disabled")
        self.rl_dl_btn.pack(side="left")

        self.rl_title = ttk.Label(f, text="No list loaded yet.", font=("Segoe UI", 10, "bold"))
        self.rl_title.grid(row=7, column=0, columnspan=4, sticky="w", padx=8, pady=(6, 0))

        tablef = ttk.Frame(f)
        tablef.grid(row=8, column=0, columnspan=4, sticky="nsew", padx=8, pady=4)
        f.rowconfigure(8, weight=1)
        cols = ("get", "series", "issues", "found", "batcave", "status")
        self.tree = ttk.Treeview(tablef, columns=cols, show="headings", height=9, selectmode="browse")
        for c, label, w, anchor in (("get", "Get", 45, "center"), ("series", "Series", 260, "w"),
                                    ("issues", "Issues", 55, "center"), ("found", "Found", 70, "center"),
                                    ("batcave", "Batcave match", 260, "w"),
                                    ("status", "Status", 90, "w")):
            self.tree.heading(c, text=label)
            self.tree.column(c, width=w, anchor=anchor, stretch=c in ("series", "batcave"))
        self.tree.tag_configure("check", foreground="#b26a00")
        self.tree.tag_configure("missing", foreground="#c62828")
        self.tree.tag_configure("off", foreground="gray")
        self.tree.tag_configure("soon", foreground="#1565c0")
        tsb = ttk.Scrollbar(tablef, command=self.tree.yview)
        self.tree.configure(yscrollcommand=tsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        tsb.pack(side="right", fill="y")
        self.tree.bind("<Button-1>", self._tree_click)
        self.tree.bind("<Double-1>", self._tree_double)

        self.rl_summary = ttk.Label(f, foreground="gray",
                                    text="Click Get to include or skip a series. Double-click a row to change its Batcave match.")
        self.rl_summary.grid(row=9, column=0, columnspan=4, sticky="w", padx=8)

    def _build_search(self, f):
        pad = {"padx": 8, "pady": 4}
        f.columnconfigure(1, weight=1)
        f.rowconfigure(3, weight=1)
        ttk.Label(f, text="Find a comic or manga").grid(row=0, column=0, sticky="w", **pad)
        box = ttk.Entry(f, textvariable=self.vars["search_query"])
        box.grid(row=0, column=1, sticky="ew", **pad)
        box.bind("<Return>", lambda e: self._search())
        self.search_btn = ttk.Button(f, text="Search", command=self._search)
        self.search_btn.grid(row=0, column=2, **pad)

        sites = ttk.Frame(f)
        sites.grid(row=1, column=1, columnspan=2, sticky="w", **pad)
        chosen = self.vars["search_sites"].get().split(",")
        self.search_sites = {}
        for name in search.SOURCES:
            var = tk.BooleanVar(value=name in chosen)
            self.search_sites[name] = var
            ttk.Checkbutton(sites, text=name, variable=var, command=self._save_search_sites).pack(side="left", padx=(0, 14))
        ttk.Label(f, text="Search in").grid(row=1, column=0, sticky="w", **pad)

        ttk.Label(f, text="Double-click a result to download it: it fills in the Single series tab.",
                  foreground="gray").grid(row=2, column=0, columnspan=3, sticky="w", **pad)
        cols = ("source", "title", "year", "info")
        self.results_tree = ttk.Treeview(f, columns=cols, show="headings", selectmode="browse")
        for c, text, width, stretch in (("source", "Site", 110, False), ("title", "Title", 480, True),
                                        ("year", "Year", 70, False), ("info", "Details", 220, False)):
            self.results_tree.heading(c, text=text)
            self.results_tree.column(c, width=width, stretch=stretch, anchor="w")
        self.results_tree.grid(row=3, column=0, columnspan=3, sticky="nsew", **pad)
        sb = ttk.Scrollbar(f, command=self.results_tree.yview)
        sb.grid(row=3, column=3, sticky="ns")
        self.results_tree.configure(yscrollcommand=sb.set)
        self.results_tree.bind("<Double-1>", lambda e: self._use_result())
        self.results_tree.bind("<Return>", lambda e: self._use_result())
        self.search_results = []

    def _save_search_sites(self):
        self.vars["search_sites"].set(",".join(n for n, v in self.search_sites.items() if v.get()))

    def _search(self):
        q = self.vars["search_query"].get().strip()
        sites = [n for n, v in self.search_sites.items() if v.get()]
        if not q:
            return
        if not sites:
            messagebox.showinfo(APP_NAME, "Tick at least one site to search.")
            return

        def job():
            print(f"Searching for '{q}'...")
            if "Batcave" in sites:                       # Batcave's search needs the browser
                with scraper.browser_session() as (page, context, ua):
                    results, problems = search.search_all(q, sites, page)
            else:
                results, problems = search.search_all(q, sites)
            search.print_summary(q, results, problems)
            self.on_ui(lambda: self._show_results(results))
        self._run(job)

    def _show_results(self, results):
        self.search_results = results
        self.results_tree.delete(*self.results_tree.get_children())
        for i, r in enumerate(results):
            self.results_tree.insert("", "end", iid=str(i), values=(r["source"], r["title"], r["year"], r["info"]))

    def _use_result(self):
        sel = self.results_tree.focus()
        if not sel or int(sel) >= len(self.search_results):
            return
        r = self.search_results[int(sel)]
        self.vars["start_url"].set(r["url"])
        self.vars["folder_name"].set(readinglist.safe_filename(r["title"]))
        self.vars["filename_prefix"].set("")           # made from the new name
        self.tabs.select(0)
        self._log(f"\nPicked {r['title']} ({r['source']}). Set the issue numbers (or tick 'Get every issue'), "
                  "then press Start.\n")

    def _toggle_rl_text(self):
        if self.rl_text_shown.get():
            self.rl_text.grid(row=self.rl_text_row, column=1, columnspan=3, sticky="ew", padx=8, pady=4)
        else:
            self.rl_text.grid_remove()

    # =================================================================
    #  helpers
    # =================================================================
    def _check_link(self):
        url = self.vars["start_url"].get().strip()
        if not url:
            self.link_check.config(text="Paste a series page, or the reader link of the first issue you want",
                                   foreground="gray")
            return
        if weebcentral.is_weebcentral(url):
            try:
                kind, _ = weebcentral.parse_link(url)
                what = "chapter link (gets its whole series)" if kind == "chapter" else "series page"
                self.link_check.config(text=f"Looks good: WeebCentral {what}. The numbers below are chapter "
                                            "numbers; 10 to 20 also gets 10.5", foreground="#2e7d32")
            except ValueError:
                self.link_check.config(text="Not a WeebCentral series or chapter link. Use one like "
                                            "https://weebcentral.com/series/<id>/<name>", foreground="#c62828")
            return
        if mangadex.is_mangadex(url):
            try:
                kind, _ = mangadex.parse_link(url)
                what = "chapter link (gets that manga, in that chapter's language)" if kind == "chapter" else "title page"
                self.link_check.config(text=f"Looks good: MangaDex {what}. The numbers below are chapter "
                                            "numbers; 10 to 20 also gets 10.5", foreground="#2e7d32")
            except ValueError:
                self.link_check.config(text="Not a MangaDex title or chapter link. Use one like "
                                            "https://mangadex.org/title/<id>/<name>", foreground="#c62828")
            return
        try:
            kind, series, issue = scraper.parse_batcave_link(url)
            if kind == "series":
                self.link_check.config(text=f"Looks good: series page {series} (the issue numbers below are "
                                            f"real issue numbers)", foreground="#2e7d32")
            else:
                self.link_check.config(text=f"Looks good: issue link, series {series}, starting at reader {issue}",
                                       foreground="#2e7d32")
        except ValueError:
            self.link_check.config(text="Not a Batcave link. Use a series page like "
                                        "https://batcave.biz/7303-action-comics-1938.html or an issue like "
                                        "https://batcave.biz/reader/9264/60124", foreground="#c62828")

    def _toggle_all(self):
        kind = self.vars["collection"].get()
        if kind == "both":                     # issues + trades only makes sense as "everything"
            self.all_issues.set(True)
        if hasattr(self, "range_label"):
            self.range_label.config(text="   Trade numbers" if kind == "trades" else "   Issues")
            self.all_box.configure(state="disabled" if kind == "both" else "normal")
        state = "disabled" if self.all_issues.get() else "normal"
        for w in self.range_boxes:
            w.configure(state=state)
        if hasattr(self, "preview"):
            self._update_preview()

    def _prefix(self):
        p = self.vars["filename_prefix"].get().strip()
        return p or "".join(self.vars["folder_name"].get().split()) or "Comic"

    def _save_dir(self):
        return os.path.abspath(os.path.expanduser(self.vars["final_root"].get().strip() or DEFAULTS["final_root"]))

    def _target_dir(self):
        if self.tabs.index("current") == 1:
            if self.plan:
                return os.path.join(self._save_dir(), readinglist.safe_filename(self.plan["name"]))
            return self._save_dir()
        return self._single_dir()

    def _single_dir(self):
        parts = [self._save_dir()]
        if self.vars["sub_path"].get().strip():
            parts.append(self.vars["sub_path"].get().strip())
        parts.append(self.vars["folder_name"].get().strip() or "Unnamed")
        return os.path.join(*parts)

    def _update_preview(self):
        try:
            n = int(self.vars["start_issue"].get())
        except ValueError:
            n = 1
        example = os.path.join(self._single_dir(), f"{self._prefix()}_{str(n).zfill(3)}{scraper.ARCHIVE_EXT}")
        kind = self.vars["collection"].get()
        if kind == "trades":
            which = "every trade" if self.all_issues.get() else f"trades {n} to {self.vars['end_issue'].get()}"
            self.preview.config(text=f"Files go in: {self._single_dir()}  ({which}, each one file: "
                                     f"e.g. {self._prefix()} - TPB {str(n).zfill(2)})")
        elif self.all_issues.get():
            extra = f"Trades\\{self._prefix()} - TPB 01" if kind == "both" else f"{self._prefix()}_Annual_01"
            self.preview.config(text=f"Files go in: {self._single_dir()}  (e.g. {self._prefix()}_001, {extra})")
        else:
            self.preview.config(text=f"First file: {example}")

    def _pick_root(self):
        d = filedialog.askdirectory(initialdir=self.vars["final_root"].get() or os.path.expanduser("~"))
        if d:
            self.vars["final_root"].set(os.path.normpath(d))

    def _open_folder(self):
        path = self._target_dir()
        if not os.path.isdir(path):
            path = self._save_dir()
        if os.path.isdir(path):
            os.startfile(path)
        else:
            messagebox.showinfo(APP_NAME, "That folder doesn't exist yet. It's created on the first download.")

    def _log(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text)
        self.log.see("end")
        self.log.configure(state="disabled")

    def _clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _drain_log(self):
        try:
            while True:
                self._log(self.log_q.get_nowait())
        except queue.Empty:
            pass
        try:
            while True:
                self.ui_q.get_nowait()()
        except queue.Empty:
            pass
        if self.worker and not self.worker.is_alive():
            self.worker = None
            self._set_busy(False)
        self.after(100, self._drain_log)

    def _collect(self):
        data = {k: v.get().strip() for k, v in self.vars.items()}
        data["rl_text"] = self.rl_text.get("1.0", "end").strip()
        data["tab"] = str(self.tabs.index("current"))
        data["verbose"] = self.verbose.get()
        data["hide_chrome"] = self.hide_chrome.get()
        data["rl_events"] = self.rl_events.get()
        data["all_issues"] = self.all_issues.get()
        return data

    def _set_verbose(self):
        scraper.VERBOSE = self.verbose.get()   # takes effect right away, even mid-run
        save_settings(self._collect())

    def _apply_browser_settings(self, s):
        scraper.CHROME_PATH = s["chrome_path"]
        scraper.CHROME_PROFILE = s["chrome_profile"]
        scraper.VERBOSE = s["verbose"]
        scraper.HIDE_CHROME = s["hide_chrome"]
        try:
            scraper.FILES_PER_FOLDER = max(0, int(s.get("files_per_folder") or 0))
        except ValueError:
            scraper.FILES_PER_FOLDER = 100

    def _set_busy(self, busy):
        state = "disabled" if busy else "normal"
        self.start_btn.config(state=state)
        self.rl_load_btn.config(state=state)
        self.rl_json_btn.config(state=state)
        if hasattr(self, "search_btn"):
            self.search_btn.config(state=state)
        has_plan = self.plan is not None
        self.rl_find_btn.config(state="normal" if (has_plan and not busy) else "disabled")
        self.rl_dl_btn.config(state="normal" if (has_plan and not busy) else "disabled")
        self.stop_btn.config(state="normal" if busy else "disabled")

    def _run(self, job):
        """Run job() in the background with its output going to the Progress box."""
        if self.worker:
            messagebox.showinfo(APP_NAME, "Wait for the current job to finish, or press Stop.")
            return
        s = self._collect()
        save_settings(s)
        self._apply_browser_settings(s)
        scraper.STOP_REQUESTED = False
        self._clear_log()
        self._set_busy(True)

        def work():
            writer = QueueWriter(self.log_q)
            with contextlib.redirect_stdout(writer), contextlib.redirect_stderr(writer):
                try:
                    job()
                except scraper.BrowserError as e:
                    print(str(e))
                except ValueError as e:      # bad link or list text: show it plainly
                    print(f"\n{e}")
                except Exception as e:      # show any crash in the log instead of closing
                    print(f"\nError: {e}")

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def on_ui(self, fn):
        """Called from the background thread: run fn on the window's thread."""
        self.ui_q.put(fn)

    # =================================================================
    #  single series
    # =================================================================
    def _start(self):
        s = self._collect()
        try:
            if mangadex.is_mangadex(s["start_url"]):
                mangadex.parse_link(s["start_url"])
            elif weebcentral.is_weebcentral(s["start_url"]):
                weebcentral.parse_link(s["start_url"])
            else:
                scraper.parse_batcave_link(s["start_url"])
        except ValueError:
            messagebox.showerror(APP_NAME, "Paste the series page or the first issue's reader link.\n"
                                 "Examples:\nhttps://batcave.biz/7303-action-comics-1938.html\n"
                                 "https://batcave.biz/reader/9264/60124\n"
                                 "https://mangadex.org/title/<id>/<name>\n"
                                 "https://weebcentral.com/series/<id>/<name>")
            return
        if not s["folder_name"]:
            messagebox.showerror(APP_NAME, "Give the comic a name (used for its folder).")
            return
        try:
            start, end = int(s["start_issue"]), int(s["end_issue"])
        except ValueError:
            if not s["all_issues"]:
                messagebox.showerror(APP_NAME, "Issue numbers must be whole numbers.")
                return
            start = end = 1
        if end < start and not s["all_issues"]:
            messagebox.showerror(APP_NAME, "The last issue can't be before the first issue.")
            return

        # Hand the boxes' values to the scraper
        scraper.START_URL = s["start_url"]
        scraper.START_ISSUE = start
        scraper.END_ISSUE = end
        scraper.FINAL_ROOT = self._save_dir()
        scraper.SUB_PATH = s["sub_path"]
        scraper.FOLDER_NAME = s["folder_name"]
        scraper.FILENAME_PREFIX = self._prefix()
        scraper.ALL_ISSUES = s["all_issues"]
        scraper.COLLECTION = s.get("collection") or "issues"
        self._run(scraper.run)

    # =================================================================
    #  reading list
    # =================================================================
    def _show_plan(self, plan):
        self.plan = plan
        self.vars["rl_last"].set(plan["name"])
        self.rl_title.config(text=f"{plan['name']}  ({len(plan['items'])} issues, {len(plan['groups'])} series)")
        self.tree.delete(*self.tree.get_children())
        for key in plan["groups"]:
            self.tree.insert("", "end", iid=key)
            self._refresh_row(key)
        self._refresh_summary()
        self._set_busy(bool(self.worker))

    def _refresh_row(self, key):
        if key not in self.plan["groups"]:
            return
        if not self.tree.exists(key) or any(k not in self.plan["groups"] for k in self.tree.get_children()):
            self._show_plan(self.plan)          # rows were just split by volume: redraw the table in order
            return
        g = self.plan["groups"][key]
        status = g.get("status") or ""
        match = g["match"]["title"] if g.get("match") else ""
        found = f"{g['found'][0]}/{g['found'][1]}" if g.get("found") and g["found"][1] else ""
        if g.get("upcoming"):
            found = (found + " " if found else "") + f"+{g['upcoming']} soon"
        partial = bool(g.get("found")) and g["found"][0] < g["found"][1]
        tags = ()
        if not g["include"]:
            tags = ("off",)
        elif status == "upcoming":
            tags = ("soon",)
        elif status == "not found":
            tags = ("missing",)
        elif status == "check" or partial:
            tags = ("check",)
        self.tree.item(key, values=("Yes" if g["include"] else "No", g["name"], g["count"], found, match,
                                    STATUS_TEXT.get(status, status) if g["include"] else "Skipped"), tags=tags)

    def _refresh_summary(self):
        if not self.plan:
            return
        gs = [g for g in self.plan["groups"].values() if g["include"]]
        issues = sum(g["count"] for g in gs)
        ok = sum(1 for g in gs if g.get("status") in ("matched", "confirmed"))
        check = sum(1 for g in gs if g.get("status") == "check")
        missing = sum(1 for g in gs if g.get("status") == "not found")
        soon = sum(g.get("upcoming") or 0 for g in gs)
        waiting = sum(1 for g in gs if g.get("status") == "upcoming")
        have = sum(g["found"][0] for g in gs if g.get("found"))
        checked = sum(1 for g in gs if g.get("found"))
        todo = len(gs) - ok - check - missing - waiting
        parts = [f"{issues} issues in {len(gs)} series", f"{ok} matched"]
        if checked:
            parts.insert(1, f"{have} issues found on Batcave")
        if check:
            parts.append(f"{check} to check (orange)")
        if missing:
            parts.append(f"{missing} not found (red)")
        if soon:
            parts.append(f"{soon} issues not out yet (blue)")
        if todo:
            parts.append(f"{todo} not searched yet")
        self.rl_summary.config(text=" - ".join(parts) + ".   Double-click a row to change its match.")

    def _rl_changed(self, key=None):
        if key:
            self._refresh_row(key)
        self._refresh_summary()
        readinglist.save_plan(self.plan)

    def _tree_click(self, event):
        if not self.plan or self.tree.identify_region(event.x, event.y) != "cell":
            return
        if self.tree.identify_column(event.x) != "#1":
            return
        key = self.tree.identify_row(event.y)
        if key and key not in self.plan["groups"]:
            self._show_plan(self.plan)          # an old row that was split by volume
            return "break"
        if key:
            g = self.plan["groups"][key]
            g["include"] = not g["include"]
            self._rl_changed(key)
            return "break"

    def _tree_double(self, event):
        key = self.tree.identify_row(event.y)
        if key and self.plan and key not in self.plan["groups"]:
            self._show_plan(self.plan)          # an old row that was split by volume
            return
        if key and self.plan and self.tree.identify_column(event.x) != "#1":
            MatchDialog(self, key)

    def _rl_load(self):
        url = self.vars["rl_url"].get().strip()
        text = self.rl_text.get("1.0", "end").strip() if self.rl_text_shown.get() else ""
        if not url and not text:
            messagebox.showerror(APP_NAME, "Paste a Comic Book Reading Orders or League of Comic Geeks link, or tick "
                                           "'Or paste a list instead' and paste the list, or open a JSON file.")
            return
        if readinglist.looks_like_json(text):       # JSON has everything in it: no website needed
            self._rl_load_json(lambda: text)
            return
        events = bool(self.rl_events.get())

        def job():
            with scraper.browser_session() as (page, context, ua):
                if url:
                    plan = readinglist.load_from_link(page, url, events=events)
                else:
                    first = text.strip().splitlines()[0].strip()
                    name = first if "#" not in first and len(first) < 80 else "Reading List"
                    plan = readinglist.load_from_text(page, text, name)
            readinglist.save_plan(plan)
            self.on_ui(lambda: self._show_plan(plan))
            print("\nNext: click '2. Find on Batcave'.")
        self._run(job)

    def _rl_open_json(self):
        path = filedialog.askopenfilename(title="Open a reading list", filetypes=[("JSON", "*.json"), ("All files", "*.*")])
        if path:
            self._rl_load_json(lambda: readinglist.read_json_file(path), os.path.splitext(os.path.basename(path))[0])

    def _rl_load_json(self, read, name="Reading List"):
        def job():
            plan = readinglist.load_from_json(read(), name)
            readinglist.save_plan(plan)
            self.on_ui(lambda: self._show_plan(plan))
            print("\nNext: click '2. Find on Batcave'.")
        self._run(job)

    def _rl_find(self, redo=False):
        plan = self.plan

        def job():
            with scraper.browser_session() as (page, context, ua):
                readinglist.find_on_batcave(page, plan, on_update=lambda g: self.on_ui(
                    lambda k=g["name"]: self._rl_changed(k)), redo=redo)
            self.on_ui(lambda: self._show_plan(plan))      # rows may have been split by volume
            print("\nCheck any orange or red rows (double-click to fix), then click '3. Download all'.")
        self._run(job)

    def _rl_download(self):
        plan = self.plan
        gs = [g for g in plan["groups"].values() if g["include"]]
        unmatched = [g["name"] for g in gs if not g.get("match")]
        if unmatched:
            names = "\n".join(unmatched[:12]) + ("\n..." if len(unmatched) > 12 else "")
            if not messagebox.askyesno(APP_NAME, f"{len(unmatched)} series have no Batcave match and will be "
                                                 f"skipped:\n\n{names}\n\nDownload the rest anyway?"):
                return
        root = self._save_dir()

        def job():
            with scraper.browser_session() as (page, context, ua):
                readinglist.download(page, context, ua, plan, root)
        self._run(job)

    # =================================================================
    #  shared
    # =================================================================
    def _stop(self):
        scraper.STOP_REQUESTED = True
        self._log("\nStopping after the current step...\n")
        self.stop_btn.config(state="disabled")

    def _open_settings(self):
        win = tk.Toplevel(self)
        win.title("Settings")
        win.transient(self)
        win.resizable(True, False)
        f = ttk.Frame(win, padding=12)
        f.pack(fill="both", expand=True)
        f.columnconfigure(1, weight=1)

        ttk.Label(f, text="Browser location").grid(row=0, column=0, sticky="w", padx=6, pady=6)
        ttk.Entry(f, textvariable=self.vars["chrome_path"], width=60).grid(row=0, column=1, sticky="ew", padx=6)

        def pick_chrome():
            p = filedialog.askopenfilename(title="Find chrome.exe or msedge.exe",
                                           filetypes=[("Browser", "chrome.exe msedge.exe"), ("Programs", "*.exe")])
            if p:
                self.vars["chrome_path"].set(os.path.normpath(p))
        ttk.Button(f, text="Browse...", command=pick_chrome).grid(row=0, column=2, padx=6)

        ttk.Label(f, text="Browser profile folder").grid(row=1, column=0, sticky="w", padx=6, pady=6)
        ttk.Entry(f, textvariable=self.vars["chrome_profile"], width=60).grid(row=1, column=1, sticky="ew", padx=6)

        ttk.Checkbutton(f, text="Run Chrome hidden (it pops up only if you need to click a check)",
                        variable=self.hide_chrome).grid(row=3, column=1, sticky="w", padx=6, pady=6)

        status = ttk.Label(f)
        status.grid(row=2, column=1, sticky="w", padx=6)

        def refresh(*_):
            typed = self.vars["chrome_path"].get().strip()
            if typed and not os.path.exists(typed):
                status.config(text="Nothing found at that location", foreground="#c62828")
                return
            found = typed or scraper.find_browser()
            if found:
                how = "" if typed else " (found automatically - leave the box empty)"
                status.config(text=f"Using {found}{how}", foreground="#2e7d32")
            else:
                status.config(text="Couldn't find Chrome or Edge - click Browse", foreground="#c62828")
        trace = self.vars["chrome_path"].trace_add("write", refresh)
        win.bind("<Destroy>", lambda e: e.widget is win and self.vars["chrome_path"].trace_remove("write", trace))
        refresh()

        ttk.Label(f, text="Files per folder").grid(row=4, column=0, sticky="w", padx=6, pady=6)
        per = ttk.Frame(f)
        per.grid(row=4, column=1, sticky="w", padx=6)
        ttk.Spinbox(per, from_=0, to=5000, increment=50, width=7,
                    textvariable=self.vars["files_per_folder"]).pack(side="left")
        ttk.Label(per, text='Big downloads go in subfolders like "001-100", "101-200" so folders open fast. '
                            '0 = one folder', foreground="gray").pack(side="left", padx=(8, 0))

        ttk.Label(f, text="Updates").grid(row=5, column=0, sticky="w", padx=6, pady=6)
        upd = ttk.Frame(f)
        upd.grid(row=5, column=1, sticky="w", padx=6)
        ttk.Checkbutton(upd, text="Check for a new version when the app starts", variable=self.vars["update_check"],
                        onvalue="1", offvalue="0").pack(side="left")
        ttk.Button(upd, text="Check now", command=self._check_updates_now).pack(side="left", padx=(12, 0))

        def done():
            save_settings(self._collect())
            win.destroy()
        ttk.Button(f, text="Save", command=done).grid(row=6, column=2, sticky="e", padx=6, pady=(10, 0))

    # =================================================================
    #  updates
    # =================================================================
    def _auto_update_check(self):
        """Quietly look for a new version (in the background, when the app starts)."""
        try:
            rel = updater.check(APP_VERSION)
        except Exception:
            return                                   # offline or GitHub busy: try next time
        if rel and rel["version"] != self.vars["update_skip"].get():
            self.on_ui(lambda: self._offer_update(rel))

    def _check_updates_now(self):
        def work():
            try:
                rel = updater.check(APP_VERSION)
            except Exception as e:
                msg = f"Couldn't check for updates: {e}"
                self.on_ui(lambda: messagebox.showwarning(APP_NAME, msg))
                return
            if rel:
                self.on_ui(lambda: self._offer_update(rel))
            else:
                self.on_ui(lambda: messagebox.showinfo(APP_NAME, f"You have the latest version ({APP_VERSION})."))
        threading.Thread(target=work, daemon=True).start()

    def _offer_update(self, rel):
        win = tk.Toplevel(self)
        win.title("Update available")
        win.transient(self)
        f = ttk.Frame(win, padding=14)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=f"Comic Scraper {rel['version']} is out", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        ttk.Label(f, text=f"You have version {APP_VERSION}.").pack(anchor="w", pady=(2, 8))
        if rel["notes"]:
            notes = tk.Text(f, height=8, width=70, wrap="word")
            notes.insert("1.0", rel["notes"])
            notes.config(state="disabled")
            notes.pack(fill="both", expand=True, pady=(0, 8))
        btns = ttk.Frame(f)
        btns.pack(fill="x")

        def now():
            win.destroy()
            self._install_update(rel)

        def skip():
            self.vars["update_skip"].set(rel["version"])
            save_settings(self._collect())
            win.destroy()
        ttk.Button(btns, text="Update now", command=now).pack(side="left")
        ttk.Button(btns, text="Later", command=win.destroy).pack(side="left", padx=6)
        ttk.Button(btns, text="Skip this version", command=skip).pack(side="right")

    def _install_update(self, rel):
        if not FROZEN:
            messagebox.showinfo(APP_NAME, "You're running Comic Scraper from its code, so update it with:\n\n"
                                          "git pull")
            return
        if not rel["exe"]:
            import webbrowser
            webbrowser.open(rel["page"])
            return
        if self.worker:
            messagebox.showinfo(APP_NAME, "Finish or stop the current job first, then update.")
            return

        def job():
            import subprocess
            import tempfile
            print(f"Downloading Comic Scraper {rel['version']}...")
            path = os.path.join(tempfile.gettempdir(), f"ComicScraper-Setup-{rel['version']}.exe")
            updater.download(rel["exe"], path, progress=lambda pct: print(f"   {pct}%"))
            print("Installing... Comic Scraper closes now and reopens by itself in a few seconds.")
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen([path, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"],
                             creationflags=flags, close_fds=True)
            self.on_ui(lambda: self.after(1500, self._on_close))
        self._run(job)

    def _show_notice(self):
        n = rules.current().get("notice") or ""
        self.notice.config(text=("Note: " + n) if n else "")

    def _quiet_note(self, msg):
        if self.verbose.get() or not msg.startswith("Site rules from GitHub"):
            print(msg)

    def _check_sites(self):
        """A quick look at each site the app uses."""
        self.check_btn.config(state="disabled", text="Checking...")
        print("Checking the sites...")
        def work():
            res = rules.check_sites()
            text = rules.check_text(res)
            def done():
                self.check_btn.config(state="normal", text="Check the sites")
                print(text)
                bad = [n for n, ok, _ in res if not ok]
                (messagebox.showwarning if bad else messagebox.showinfo)(
                    "Check the sites", ("Problems with " + ", ".join(bad) + ".\n\n" if bad else "All the sites are working.\n\n") + text)
            self.ui_q.put(done)
        threading.Thread(target=work, daemon=True).start()

    def _toggle_share(self):
        if self.share_on.get():
            try:
                addr = self.share.start(self._save_dir())
            except OSError as e:
                self.share_on.set(False)
                messagebox.showerror("Share with my phone", f"Couldn't start sharing on port {share.PORT}: {e}")
                return
            self.vars["share"].set("1")
            self.share_label.config(text=f"In Longbox: Get comics > Connect a library, and paste  {addr}", foreground="#2e7d32")
            self.share_copy.pack(side="left")
            print(f"Sharing {self._save_dir()} with phones on this Wi-Fi at {addr}")
            print("   If Windows asks, allow Comic Scraper on private networks.")
        else:
            self.share.stop()
            self.vars["share"].set("0")
            self.share_label.config(text="In Longbox: Get comics > Connect a library", foreground="gray")
            self.share_copy.pack_forget()
        save_settings(self._collect())

    def _copy_share(self):
        self.clipboard_clear()
        self.clipboard_append(self.share.address())
        self.share_copy.config(text="Copied")
        self.after(1500, lambda: self.share_copy.config(text="Copy address"))

    def _on_close(self):
        self.share.stop()
        save_settings(self._collect())
        if self.plan:
            readinglist.save_plan(self.plan)
        scraper.STOP_REQUESTED = True
        self.destroy()


class MatchDialog(tk.Toplevel):
    """Pick, search for, or paste the Batcave series for one row of the reading list."""

    def __init__(self, app, key):
        super().__init__(app)
        self.app, self.key = app, key
        self.g = app.plan["groups"][key]
        self.title(f"Batcave match: {self.g['name']}")
        self.transient(app)
        self.geometry("620x440")
        f = ttk.Frame(self, padding=12)
        f.pack(fill="both", expand=True)
        f.columnconfigure(0, weight=1)

        year = f" (series started {self.g['year']})" if self.g.get("year") else ""
        ttk.Label(f, text=f"{self.g['name']}{year} - {self.g['count']} issues in the list",
                  font=("Segoe UI", 10, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")

        if self.g.get("found") and self.g["found"][1]:
            have, need = self.g["found"]
            note = f"The chosen Batcave page has {have} of the {need} issues that are out."
            if self.g.get("upcoming"):
                note += f" {self.g['upcoming']} more aren't released yet."
            if self.g.get("missing"):
                shown = ", ".join(self.g["missing"][:8]) + (" ..." if len(self.g["missing"]) > 8 else "")
                note += f" Missing: {shown}"
            ttk.Label(f, text=note, foreground="#b26a00" if have < need else "#2e7d32",
                      wraplength=580).grid(row=6, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Label(f, text="Pick the right series:").grid(row=1, column=0, sticky="w", pady=(10, 2))
        self.box = tk.Listbox(f, height=9, activestyle="none")
        self.box.grid(row=2, column=0, columnspan=2, sticky="nsew")
        f.rowconfigure(2, weight=1)
        self.box.bind("<Double-1>", lambda e: self._use_selected())

        search = ttk.Frame(f)
        search.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        search.columnconfigure(1, weight=1)
        ttk.Label(search, text="Search Batcave for").grid(row=0, column=0, padx=(0, 6))
        self.query = tk.StringVar(value=self.g["name"])
        ttk.Entry(search, textvariable=self.query).grid(row=0, column=1, sticky="ew")
        self.search_btn = ttk.Button(search, text="Search", command=self._search)
        self.search_btn.grid(row=0, column=2, padx=(6, 0))

        paste = ttk.Frame(f)
        paste.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        paste.columnconfigure(1, weight=1)
        ttk.Label(paste, text="Or paste its Batcave page").grid(row=0, column=0, padx=(0, 6))
        self.link = tk.StringVar()
        ttk.Entry(paste, textvariable=self.link).grid(row=0, column=1, sticky="ew")

        btns = ttk.Frame(f)
        btns.grid(row=5, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(btns, text="Skip this series", command=self._skip).pack(side="left")
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="left", padx=6)
        ttk.Button(btns, text="Use this", command=self._use_selected).pack(side="left")
        self._fill()

    def _fill(self):
        self.box.delete(0, "end")
        current = (self.g.get("match") or {}).get("url")
        for i, c in enumerate(self.g.get("candidates") or []):
            mark = "   (current)" if c["url"] == current else ""
            self.box.insert("end", f"{c['title']}{mark}")
            if c["url"] == current:
                self.box.selection_set(i)
        if not self.g.get("candidates"):
            self.box.insert("end", "(no results yet - search below or paste a link)")

    def _search(self):
        q = self.query.get().strip()
        if not q:
            return
        g = self.g

        def job():
            print(f"Searching Batcave for '{q}'...")
            with scraper.browser_session() as (page, context, ua):
                found = readinglist.batcave_search(page, q, True, max_pages=5)
            for c in found:
                c["score"] = readinglist.score_candidate(g, c)
            found.sort(key=lambda c: -c["score"])
            print(f"   {len(found)} results")

            def show():
                g["candidates"] = found[:50]
                if self.winfo_exists():
                    self._fill()
            self.app.on_ui(show)
        self.app._run(job)

    def _use_selected(self):
        link = self.link.get().strip()
        if link:
            if "/reader/" in link:
                messagebox.showerror(APP_NAME, "That's a reader link for one issue. Paste the series page "
                                               "instead (the page that lists all its issues).", parent=self)
                return
            if not link.startswith("http"):
                messagebox.showerror(APP_NAME, "Paste the full link, starting with https://", parent=self)
                return
            self.g["match"] = {"title": link, "name": "", "year": None, "url": link}
        else:
            sel = self.box.curselection()
            cands = self.g.get("candidates") or []
            if not sel or sel[0] >= len(cands):
                messagebox.showinfo(APP_NAME, "Pick a series from the list, or paste a link.", parent=self)
                return
            c = cands[sel[0]]
            self.g["match"] = {k: c[k] for k in ("title", "name", "year", "url")}
        self.g["status"] = "confirmed"
        self.g["include"] = True
        self.g.pop("found", None)          # re-counted on the next "Find on Batcave"
        self.g.pop("extra", None)
        self.app._rl_changed(self.key)
        self.destroy()

    def _skip(self):
        self.g["include"] = False
        self.app._rl_changed(self.key)
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
