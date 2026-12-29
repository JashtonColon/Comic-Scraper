# Comic Scraper engine. The app window (gui.py) fills in these settings for you;
# they're only used directly if you run:  python app/scraper.py
#
# =====================================================================
#  WHAT TO DOWNLOAD  -  change these for each comic run
# =====================================================================

# Link to the FIRST issue you want. Format: https://batcave.biz/reader/<series id>/<issue id>
START_URL = "https://batcave.biz/reader/9264/60124"
START_ISSUE = 1          # number used for the first file (LongHalloween_001)
END_ISSUE = 4            # last issue number to download

# Where the files are saved:  FINAL_ROOT \ SUB_PATH \ FOLDER_NAME \ FILENAME_PREFIX_001.cbz
FINAL_ROOT = "finalcomics"
SUB_PATH = "Batman"              # set to "" to skip this level
FOLDER_NAME = "Long Halloween"
FILENAME_PREFIX = "LongHalloween"
ARCHIVE_EXT = ".cbz"             # ZIP comic archive; works in Calibre and ComicsPlusPlus
FILES_PER_FOLDER = 100           # split big downloads into subfolders of this many ("001-100", "101-200"); 0 = never
COLLECTION = "issues"            # Batcave: "issues", "trades" (TPBs, HCs, omnibuses) or "both"
ALL_ISSUES = False               # True = ignore START/END_ISSUE and download everything in the series


# =====================================================================
#  CHROME SETUP  -  set once for your computer, then leave alone
# =====================================================================

# Where Chrome is installed. Leave "" to find Chrome (or Microsoft Edge) automatically.
CHROME_PATH = ""

# Separate browser profile the scraper uses (keeps your Cloudflare pass between runs).
# Leave "" to use the app's own data folder.
CHROME_PROFILE = ""

USE_MY_CHROME = True     # True = open/reuse that normal Chrome window (gets past Cloudflare)
HIDE_CHROME = True       # True = keep the Chrome window off-screen; it pops up only for a "verify you are human" check
DEBUG_PORT = 9222        # only change if something else uses this port
HEADLESS = False         # only used when USE_MY_CHROME = False


# =====================================================================
#  ADVANCED  -  usually no need to touch
# =====================================================================

VERBOSE = False          # True = show every step; False = one line per issue (details only on problems)
SITE_URL = "https://batcave.biz"
PAGE_WORKERS = 8         # parallel image downloads per issue
STEP_DELAY = 0.15        # seconds between page turns (lower = faster)
MAX_STALLS = 8           # give up flipping after this many turns with no progress
JPEG_QUALITY = 92        # quality when converting WebP/AVIF pages to JPEG
DEBUG_SCREENSHOT = "debug_stuck.png"   # saved in the app data folder
DEBUG_HTML = "debug_stuck.html"


# =====================================================================
#  CODE BELOW  -  no settings past this line
# =====================================================================

import contextlib
import io
import os
import re
import subprocess
import time
import zipfile
import requests
from concurrent.futures import ThreadPoolExecutor
import rules
try:
    from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
except ImportError:                     # the Android app has no Playwright: android_bridge drives a WebView
    sync_playwright = None

    class PWTimeout(Exception):
        """Something didn't appear on the page in time."""

# Set by the Android app (android_bridge.session): a context manager that yields
# (page, context, user_agent) for its built-in browser instead of Chrome.
ANDROID_BROWSER = None


# ---- where the app keeps its own files (settings, browser profile, debug output) ----
if os.name == "nt":
    APP_DATA = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "ComicScraper")
else:
    APP_DATA = os.path.join(os.path.expanduser("~"), ".comicscraper")
os.makedirs(APP_DATA, exist_ok=True)


def find_browser():
    """Return the path of an installed Chrome, or Edge (built into Windows), or "" if neither."""
    if os.name != "nt":
        return ""
    roots = [os.environ.get(v) for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    candidates = []
    for sub in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"):
        candidates += [os.path.join(r, sub) for r in roots if r]
    for path in candidates:
        if os.path.exists(path):
            return path
    return ""


def browser_path():
    return CHROME_PATH if CHROME_PATH and os.path.exists(CHROME_PATH) else find_browser()


def profile_path():
    return CHROME_PROFILE or os.path.join(APP_DATA, "browser-profile")


def parse_reader_url(url):
    """'https://batcave.biz/reader/9264/60124' -> ('9264', 60124). Raises ValueError if it isn't one."""
    clean = url.split("#")[0].split("?")[0].strip().rstrip("/")
    parts = clean.split("/")
    if "/reader/" not in clean or len(parts) < 2:
        raise ValueError("not a reader link")
    series, issue = parts[-2], parts[-1]
    if not series.isdigit() or not issue.isdigit():
        raise ValueError("not a reader link")
    return series, int(issue)


SERIES_PAGE_RE = re.compile(r"^https?://[^/]+/(\d+)-[^/?#]+\.html", re.I)


def parse_batcave_link(url):
    """A Batcave link of either kind:
         series page  https://batcave.biz/7303-action-comics-1938.html  -> ("series", "7303", None)
         issue        https://batcave.biz/reader/9264/60124             -> ("reader", "9264", 60124)
       Raises ValueError for anything else."""
    url = url.strip()
    m = SERIES_PAGE_RE.match(url)
    if m:
        return "series", m.group(1), None
    series, issue = parse_reader_url(url)
    return "reader", series, issue


def series_page_url(url):
    """Just the series page address, without '#chapters' and the like."""
    m = SERIES_PAGE_RE.match(url.strip())
    return m.group(0) if m else None


# ---- output: step-by-step detail is held back unless VERBOSE or something goes wrong ----
_held = []
_show_all = False


def batch_folder(folder, number, total, width=3, extra=""):
    """Big downloads are slow to open in one folder, so file number `number` goes in a subfolder of
    FILES_PER_FOLDER: issue 7 -> "001-100", issue 250 -> "201-300". `total` is the highest number in
    the download: nothing is split until it's bigger than FILES_PER_FOLDER. `extra` is a named folder
    instead ("Annuals"), used only when splitting."""
    n = FILES_PER_FOLDER
    if not n or n < 1 or total <= n:
        return folder
    if extra:
        return os.path.join(folder, extra)
    lo = (max(1, number) - 1) // n * n + 1
    return os.path.join(folder, f"{str(lo).zfill(width)}-{str(lo + n - 1).zfill(width)}")


# "Comic_007.cbz", "Comic_Annual_03.cbz", "Manga_010.5.cbz": the number at the end of a file name
_NUMBERED_RE = re.compile(r"_(annual_)?(\d+(?:\.\d+)?)\.(cbz|cbr|zip)$", re.I)


def file_number(name):
    """('annual' or '', number text without leading zeros) for a numbered comic file, else None."""
    m = _NUMBERED_RE.search(name or "")
    if not m:
        return None
    whole, _, frac = m.group(2).partition(".")
    return ("annual" if m.group(1) else "", str(int(whole)) + (f".{frac}" if frac else ""))


def _same_number_in(folder, filename):
    """A comic in `folder` with the same issue number as `filename`, whatever its name starts with
    (an earlier download with another file name prefix), or None."""
    want = file_number(filename)
    if not want or not os.path.isdir(folder):
        return None
    try:
        for entry in os.scandir(folder):
            if entry.is_file() and file_number(entry.name) == want:
                return entry.path
    except OSError:
        pass
    return None


def tidy_into_batches(folder, total, width=3, number_of=None):
    """When a download is big enough for numbered subfolders, move the comics an earlier, smaller
    download left in the main folder into theirs, so everything lives in one place and nothing is
    fetched twice. number_of(name) gives a file's place (default: the issue number at the end of
    its name); annuals go in "Annuals". Returns how many files moved."""
    n = FILES_PER_FOLDER
    if not n or n < 1 or total <= n or not os.path.isdir(folder):
        return 0
    moved = 0
    try:
        names = [e.name for e in os.scandir(folder) if e.is_file()]
    except OSError:
        return 0
    for name in names:
        if not name.lower().endswith((".cbz", ".cbr", ".zip")) or name.endswith(".part"):
            continue
        if number_of:
            num, extra = number_of(name), ""
        else:
            fn = file_number(name)
            num = int(float(fn[1])) if fn else None
            extra = "Annuals" if fn and fn[0] else ""
        if num is None:
            continue
        dest_dir = batch_folder(folder, num, total, width, extra)
        dest = os.path.join(dest_dir, name)
        if dest_dir == folder or os.path.exists(dest):
            continue
        try:
            os.makedirs(dest_dir, exist_ok=True)
            os.replace(os.path.join(folder, name), dest)
            moved += 1
        except OSError:
            pass
    if moved:
        print(f"Moved {moved} comic{'s' if moved != 1 else ''} already in the folder into the numbered folders")
    return moved


def batch_path(folder, filename, number, total, width=3, extra=""):
    """The full path for a file (see batch_folder). A comic already downloaded by an earlier run,
    in the main folder or a numbered one, is found (and moved into the right folder), so it
    isn't downloaded again, even if its file name starts differently."""
    path = os.path.join(batch_folder(folder, number, total, width, extra), filename)
    flat = os.path.join(folder, filename)
    if os.path.exists(path):
        return path
    if path == flat and FILES_PER_FOLDER and FILES_PER_FOLDER > 0:
        # a smaller download than last time: use the subfolder an earlier, bigger run put it in
        split = os.path.join(batch_folder(folder, number, FILES_PER_FOLDER + 1, width, extra), filename)
        if os.path.exists(split):
            return split
        found = _same_number_in(os.path.dirname(split), filename)
        if found:
            return found
    if path != flat and os.path.exists(flat):
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            os.replace(flat, path)
            return path
        except OSError:
            return flat
    # the same issue saved under another name: in the target folder, or still in the main folder
    for where in dict.fromkeys([os.path.dirname(path), folder]):
        found = _same_number_in(where, filename)
        if not found:
            continue
        if os.path.dirname(found) == os.path.dirname(path):
            return found
        dest = os.path.join(os.path.dirname(path), os.path.basename(found))
        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            os.replace(found, dest)
            return dest
        except OSError:
            return found
    return path


def detail(msg):
    """A step-by-step line: shown in verbose mode, otherwise kept in case of a problem."""
    if VERBOSE or _show_all:
        print(msg)
    else:
        _held.append(msg)


def problem(msg):
    """Something went wrong: show what led up to it, then the problem itself."""
    global _show_all
    if not VERBOSE and not _show_all:
        for line in _held:
            print(line)
    _held.clear()
    _show_all = True       # keep showing detail for the rest of this issue
    print(msg)


def new_issue_log():
    global _show_all
    _held.clear()
    _show_all = False


# Reads every page slot in the reader and whatever image URL it currently has
COLLECT_JS = """
() => {
  const wraps = Array.from(document.querySelectorAll('.reader__item-wrap'));
  const active = document.querySelector('.reader__item-wrap.active');
  return {
    total: wraps.length,
    active: active ? active.dataset.page : null,
    pages: wraps.map(w => {
      const img = w.querySelector('img');
      // full address even before the image has loaded (a bare attribute can be a short path)
      const raw = img ? (img.getAttribute('src') || img.dataset.src || '') : '';
      let src = img && img.currentSrc ? img.currentSrc : (raw ? new URL(raw, location.href).href : '');
      if (src === location.href) src = '';
      return [parseInt(w.dataset.page), src];
    })
  };
}
"""

ACTIVE_JS = "() => { const a = document.querySelector('.reader__item-wrap.active'); return a ? a.dataset.page : null; }"


def wait_for_active_change(page, prev, timeout=1.5):
    end = time.time() + timeout
    while time.time() < end:
        if page.evaluate(ACTIVE_JS) != prev:
            return True
        time.sleep(0.1)
    return False


def turn_page(page, prev_active):
    """Go to the next page: try the arrow key first, then click the right side of the reader."""
    page.keyboard.press("ArrowRight")
    if wait_for_active_change(page, prev_active):
        return True
    vp = page.viewport_size or {"width": 1280, "height": 900}
    page.mouse.click(int(vp["width"] * 0.85), int(vp["height"] * 0.5))
    return wait_for_active_change(page, prev_active)


_TASKBAR_HIDDEN = set()     # window handles we took off the taskbar


def set_taskbar_button(show):
    """Windows only: remove the hidden scraper Chrome window's taskbar (and Alt+Tab) button,
    or put it back. Only touches Chrome windows parked off-screen that are NOT minimized, which
    is how the scraper's window sits; your own Chrome windows (minimized or not) are left alone."""
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        GWL_EXSTYLE, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = -20, 0x00000080, 0x00040000
        SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
        if show:
            targets = list(_TASKBAR_HIDDEN)
            _TASKBAR_HIDDEN.clear()
        else:
            targets = []

            @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            def visit(hwnd, _):
                cls = ctypes.create_unicode_buffer(64)
                user32.GetClassNameW(hwnd, cls, 64)
                if cls.value == "Chrome_WidgetWin_1" and user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
                    r = wintypes.RECT()
                    user32.GetWindowRect(hwnd, ctypes.byref(r))
                    if r.left <= -20000 and r.top <= -20000:       # parked off-screen by us
                        targets.append(hwnd)
                return True
            user32.EnumWindows(visit, 0)
            _TASKBAR_HIDDEN.update(targets)
        for hwnd in targets:
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if show:
                new = (style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
            else:
                new = (style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
            if new != style:
                user32.ShowWindow(hwnd, SW_HIDE)              # the taskbar only notices after a hide/show
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new)
                user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
    except Exception as e:
        detail(f"   (couldn't change Chrome's taskbar button: {e})")


def set_chrome_visible(page, visible):
    """Move the scraper's Chrome window on-screen or off-screen (it keeps running either way)."""
    if hasattr(page, "set_visible"):     # Android: show or hide the app's built-in browser
        page.set_visible(visible)
        return
    if not (USE_MY_CHROME and HIDE_CHROME):
        return
    if visible:
        set_taskbar_button(True)
    try:
        cdp = page.context.new_cdp_session(page)
        win = cdp.send("Browser.getWindowForTarget")["windowId"]
        cdp.send("Browser.setWindowBounds", {"windowId": win, "bounds": {"windowState": "normal"}})
        if visible:
            bounds = {"left": 100, "top": 60, "width": 1280, "height": 900}
        else:
            bounds = {"left": -32000, "top": -32000, "width": 1280, "height": 900}
        cdp.send("Browser.setWindowBounds", {"windowId": win, "bounds": bounds})
        if visible:
            page.bring_to_front()
        cdp.detach()
    except Exception as e:
        detail(f"   (couldn't {'show' if visible else 'hide'} Chrome: {e})")
    if not visible:
        time.sleep(0.2)                  # let Windows register the move before checking positions
        set_taskbar_button(False)


READER_SELECTOR = ".reader__item-wrap, img.reader__item"


def wait_for_reader(page, first_load, selector=READER_SELECTOR, js_condition=None):
    """Wait for the page content to load (the comic by default, or `selector` / `js_condition`).
    If it doesn't show up quickly while Chrome is hidden, it's almost always a Cloudflare
    check, so show the window for the user to click."""
    long_wait = 90000 if first_load else 45000

    def wait(timeout):
        if js_condition:
            page.wait_for_function(js_condition, timeout=timeout)
        else:
            page.wait_for_selector(selector, timeout=timeout)

    if not (USE_MY_CHROME and HIDE_CHROME):
        wait(long_wait)
        return
    try:
        wait(12000)
        return
    except PWTimeout:
        pass
    print("The site wants a 'verify you are human' check: click it in the browser that just popped up.")
    set_chrome_visible(page, True)
    try:
        wait(max(long_wait, 120000))
        print("Thanks! Hiding Chrome again.")
    finally:
        set_chrome_visible(page, False)


# Image links that appear anywhere in the reader page's code (often the full list is there)
SOURCE_URLS_JS = r"""
(r) => {
  // r: from the site rules (rules.py): the text in a page picture's address, and the links to ignore
  // Batcave: the page's code lists placeholder pictures, and the reader's own scripts swap in the real
  // ones (window.__DATA__.images). Use that list once it's been swapped; never the one in the code.
  const D = window.__DATA__, inline = [...document.scripts].map(s => s.textContent).find(t => t.includes('__DATA__')) || '';
  if (D && Array.isArray(D.images)) {
    const base = u => String(u).split('?')[0].split('/').pop();
    const live = D.images.map(String).filter(u => /^https?:/.test(u));
    return live.length && !live.some(u => inline.includes(base(u))) ? live : [];   // []: flip the pages instead
  }
  const esc = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const html = document.documentElement.innerHTML.replace(/\\\//g, '/').replace(/&amp;/g, '&');
  const re = new RegExp(`https?:\\/\\/[^"'\\s<>()]*${esc(r.image)}[^"'\\s<>()]*?\\.(?:jpe?g|png|webp|avif|gif)(?:\\?[^"'\\s<>()]*)?`, 'gi');
  const skip = new RegExp(r.ignore, 'i'), out = [];
  // the site's own icons and logos are in the code too: only the pages count
  for (const m of html.matchAll(re)) if (!out.includes(m[0]) && !skip.test(m[0])) out.push(m[0]);
  return out;
}
"""


def urls_from_source(page, data, found):
    """If the page code lists exactly one image link per page, in order, and it agrees with the
    pages already loaded (token included), use it and skip flipping. Otherwise return None."""
    total = data["total"]
    if not total or not found:
        return None
    try:
        listed = page.evaluate(SOURCE_URLS_JS, rules.js())
    except Exception:
        return None
    # the code also contains the <img> tags already on the page; keep each link once, in order
    if len(listed) != total:
        return None
    for num, src in found.items():
        if not (1 <= num <= total) or listed[num - 1] != src:
            return None
    return listed


def collect_image_urls(page, url, first_load=False):
    detail("Opening reader...")
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    # Long wait on the very first load in case a Cloudflare check needs solving
    detail("Waiting for reader pages to appear...")
    try:
        wait_for_reader(page, first_load)
    except PWTimeout:
        shot = os.path.join(APP_DATA, DEBUG_SCREENSHOT)
        html = os.path.join(APP_DATA, DEBUG_HTML)
        page.screenshot(path=shot, full_page=True)
        with open(html, "w", encoding="utf-8") as f:
            f.write(page.content())
        problem(f"Reader didn't load. Page title: '{page.title()}'")
        problem(f"Saved a screenshot of what Chrome showed: {shot}")
        raise
    time.sleep(0.6)

    found = {}
    stalls = 0
    first_pass = True
    while True:
        data = page.evaluate(COLLECT_JS)
        before = len(found)
        for num, src in data["pages"]:
            if src and not src.startswith("data:") and rules.js()["image"] in src and num not in found:
                found[num] = src
        if first_pass:
            first_pass = False
            listed = urls_from_source(page, data, found)
            if listed:
                detail(f"All {len(listed)} image links were in the page code (no flipping needed)")
                return listed

        total = data["total"]
        detail(f"On page {data['active']} | image URLs found: {len(found)}/{total}")
        if total and len(found) >= total:
            break

        stalls = 0 if len(found) > before else stalls + 1
        if stalls >= MAX_STALLS:
            problem(f"Stopped flipping at {len(found)}/{total} pages")
            break

        if STOP_REQUESTED:
            break
        turn_page(page, data["active"])
        time.sleep(STEP_DELAY)

    return [found[k] for k in sorted(found)]


def make_session(context, user_agent):
    s = requests.Session()
    s.headers["User-Agent"] = user_agent
    for c in context.cookies():
        s.cookies.set(c["name"], c["value"], domain=c["domain"], path=c.get("path", "/"))
    return s


def sniff_format(data):
    """Identify the real image type from the file's first bytes (ignores what the server claims)."""
    if not data or len(data) < 12:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:12] in (b"ftypavif", b"ftypavis"):
        return "avif"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    return None


def normalize_image(data, url):
    """Return (ext, bytes) as JPEG/PNG that any comic reader can open, or (None, None) if not an image."""
    fmt = sniff_format(data)
    if fmt in ("jpg", "png"):
        return "." + fmt, data
    if fmt is None:
        preview = data[:80].decode("utf-8", "replace").replace("\n", " ") if data else "<empty>"
        problem(f"Not an image: {url[:70]}... starts with: {preview!r}")
        return None, None
    # webp / avif / gif -> convert to JPEG for reader compatibility
    try:
        from PIL import Image
        if fmt == "avif":
            try:
                import pillow_avif  # type: ignore  # noqa: F401  (optional, only needed on older Pillow)
            except ImportError:
                pass
        img = Image.open(io.BytesIO(data)).convert("RGB")
        out = io.BytesIO()
        img.save(out, "JPEG", quality=JPEG_QUALITY)
        return ".jpg", out.getvalue()
    except Exception as e:
        problem(f"Couldn't convert {fmt} page ({e}); saving as-is")
        return "." + fmt, data


def download_with_requests(session, url, referer):
    headers = {
        "Referer": referer,
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    try:
        r = session.get(url, headers=headers, timeout=20)
        if r.status_code == 200 and r.content:
            return normalize_image(r.content, url)
    except Exception:
        pass
    return None, None


def download_with_browser(context, url, referer):
    try:
        r = context.request.get(url, headers={"Referer": referer}, timeout=15000)
        if r.ok:
            return normalize_image(r.body(), url)
        problem(f"Image failed: {url[:80]}... (Status: {r.status})")
    except Exception as e:
        problem(f"Image error: {url[:80]}... ({e})")
    return None, None


def _referers(referer, urls):
    return referer if isinstance(referer, list) else [referer] * len(urls)


def fetch_pages(urls, referer, session):
    """Download all page images with plain HTTP, in parallel. Safe to run in a background thread.
    referer is one reader link, or one per image (when several parts are joined into one file)."""
    refs = _referers(referer, urls)
    with ThreadPoolExecutor(max_workers=PAGE_WORKERS) as ex:
        return list(ex.map(lambda pair: download_with_requests(session, pair[0], pair[1]), zip(urls, refs)))


# ---- comic details: a ComicInfo.xml inside each comic (series, number, year, writer...), the
#      format comic readers like Longbox, Komga and ComicRack read ----
SERIES_INFO = {}        # the series being downloaded: Series, Year, Publisher, Writer, Penciller, Genre, Summary, Web, Manga
_INFO_FOR = {}          # one comic's own fields (Number, Title, Format...), by where it's saved
INFO_ORDER = ["Title", "Series", "Number", "Volume", "Summary", "Notes", "Year", "Writer", "Penciller", "Publisher",
              "Genre", "Web", "PageCount", "LanguageISO", "Format", "Manga"]


def _key(path):
    return os.path.normcase(os.path.abspath(path))


def note_comic(save_path, **fields):
    """Details for the comic that will be saved at save_path (added to SERIES_INFO's)."""
    _INFO_FOR[_key(save_path)] = {k: v for k, v in fields.items() if v not in (None, "")}


def label_fields(label):
    """'#5' -> Number 5; 'Annual #2' -> an annual; 'Trade: 2017 Edition TPB 01' -> a TPB by name."""
    label = str(label)
    m = re.match(r"^#\s*(.+)$", label)
    if m:
        return {"Number": m.group(1)}
    m = re.match(r"^Annual\s*#?\s*(.+)$", label, re.I)
    if m:
        return {"Number": m.group(1), "_annual": True}
    if label.startswith("Trade: "):
        return {"Title": label[7:], "Format": "TPB"}
    if re.fullmatch(r"\d+(\.\d+)?", label):
        return {"Number": label}
    return {"Title": label, "Format": "Special"}


def comic_info_xml(fields, pages=None):
    f = {k: str(v).strip() for k, v in fields.items() if v not in (None, "") and not k.startswith("_")}
    if fields.get("_annual") and f.get("Series") and "annual" not in f["Series"].lower():
        f["Series"] += " Annual"
    if pages:
        f["PageCount"] = str(pages)
    f.setdefault("LanguageISO", "en")
    f.setdefault("Notes", "Saved by Comic Scraper")
    esc = lambda s: re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    rows = [f"  <{k}>{esc(f[k])}</{k}>" for k in INFO_ORDER if k in f]
    return ('<?xml version="1.0" encoding="utf-8"?>\n<ComicInfo xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xmlns:xsd="http://www.w3.org/2001/XMLSchema">\n' + "\n".join(rows) + "\n</ComicInfo>\n")


def series_info(meta, title, url, manga=False):
    """SERIES_INFO from a series page's details. 'Teen Titans (2003)' -> Series 'Teen Titans', Year 2003."""
    meta = meta or {}
    title = (title or meta.get("title") or "").strip()
    m = re.match(r"^(.*?)\s*\((\d{4})[^)]*\)\s*$", title)
    year = m.group(2) if m else (re.search(r"(\d{4})", str(meta.get("year") or "")) or [None, None])[1]
    out = {"Series": m.group(1) if m else title, "Year": year, "Volume": year, "Publisher": meta.get("publisher"),
           "Writer": meta.get("writer"), "Penciller": meta.get("artist"), "Genre": meta.get("genre"),
           "Summary": (meta.get("summary") or "")[:3000], "Web": url}
    if manga:
        out["Manga"] = "YesAndRightToLeft"
    return {k: v for k, v in out.items() if v}


# Pages some uploads add that aren't part of the comic. Each is a 12x16 grid of grey levels of a
# shrunk copy of the page; a page whose grid has the same shape (after evening out brightness and
# contrast) is left out. Only the first page and the last two are checked, and never in a comic
# of fewer than 5 pages. Longbox (Grab.java and desktop/lib/grab.js) has the same list and rules.
AD_PAGES = [            # (name, grid); one page can come in a few versions
    ("Newcomic.org", [168,168,168,168,168,168,168,168,168,168,168,168,182,158,170,157,158,158,167,166,160,168,158,178,220,219,185,188,190,191,186,204,196,191,217,219,242,242,233,229,229,229,229,229,230,219,241,242,254,254,254,254,254,254,254,254,254,254,254,254,142,148,165,163,153,160,169,150,157,158,135,145,46,84,67,101,115,86,117,71,95,74,75,74,83,89,55,81,80,102,102,65,76,65,53,57,39,57,54,115,99,68,88,84,125,101,73,80,209,205,197,203,211,221,214,214,214,213,213,223,161,111,157,186,189,146,177,159,171,186,187,171,96,96,111,134,132,91,112,86,96,86,78,110,79,92,120,109,81,91,73,91,100,71,81,148,55,61,78,61,79,63,67,61,99,63,76,79,59,66,65,88,63,66,62,62,87,111,87,101,54,79,92,140,79,82,39,60,82,97,177,127]),
    ("Newcomic.org", [147,147,147,147,147,147,147,147,147,147,147,147,171,171,171,171,171,171,170,171,171,171,171,171,193,174,177,173,174,173,180,179,176,181,174,189,232,231,202,194,195,196,195,207,202,188,228,232,252,252,252,252,252,252,252,252,252,252,252,252,165,167,184,181,174,179,185,169,178,178,158,167,47,80,68,98,113,86,116,72,95,73,73,73,72,86,59,86,77,88,93,71,76,70,54,58,136,141,137,186,178,153,168,157,192,176,159,163,175,142,159,171,192,178,187,177,190,192,191,182,104,91,109,144,141,91,118,91,100,100,92,128,77,90,121,111,81,91,79,85,97,71,78,137,53,64,76,60,77,58,65,63,94,76,72,81,53,71,86,127,75,80,53,56,90,108,123,116,91,83,82,118,68,65,41,61,72,96,165,115,82,113,128,138,100,117,106,105,137,124,127,71]),   # with "www.comicsall.net" along the bottom
    ("Newcomic.org", [147,147,147,147,147,147,147,147,147,147,147,147,172,171,173,172,172,172,170,173,171,173,171,173,198,178,176,175,176,176,182,182,179,183,178,192,235,235,209,198,200,201,200,212,206,194,231,235,253,253,253,253,253,253,253,253,253,253,253,253,128,140,154,150,145,150,163,143,151,146,131,134,57,79,60,99,117,91,110,62,90,70,61,74,61,77,58,94,74,75,92,78,87,81,58,60,169,171,164,193,201,188,189,186,206,197,191,197,157,111,144,177,182,144,168,152,162,175,172,168,91,99,119,129,125,82,106,85,92,77,66,113,70,75,97,85,75,89,68,75,112,69,83,115,51,66,64,74,65,59,66,66,83,99,78,100,57,76,91,133,78,83,43,58,85,98,168,121,100,97,102,127,76,84,63,73,97,117,139,95,37,59,87,91,78,81,82,82,94,64,64,27]),   # ... and "Read more FREE comics on ReadComicOnline"
]
AD_LIMIT = 0.35          # copies of the page score under 0.15, real comic pages over 0.7


def _grey_grid(data):
    from PIL import Image
    g = Image.open(io.BytesIO(data)).convert("L")
    g.draft("L", (480, 640))                     # JPEGs decode small: quick
    g.thumbnail((240, 320))
    w, h = g.size
    px = g.load()
    out = []
    for gy in range(16):
        for gx in range(12):
            x0, x1, y0, y1 = gx * w // 12, (gx + 1) * w // 12, gy * h // 16, (gy + 1) * h // 16
            v = [px[x, y] for y in range(y0, max(y1, y0 + 1)) for x in range(x0, max(x1, x0 + 1))]
            out.append(sum(v) / len(v))
    return out


def _evened(v):
    m = sum(v) / len(v)
    sd = (sum((x - m) ** 2 for x in v) / len(v)) ** 0.5 or 1
    return [(x - m) / sd for x in v]


def ad_page(data):
    """The name of the ad this page is (see AD_PAGES), or None."""
    try:
        mine = _evened(_grey_grid(data))
    except Exception:
        return None
    for name, grid in AD_PAGES:
        ref = _evened(grid)
        if sum(abs(a - b) for a, b in zip(mine, ref)) / len(ref) < AD_LIMIT:
            return name
    return None


DECOY_WHY = "Batcave sent placeholder pages (grey stripes) instead of this comic"
DECOY_PAUSE = 180               # seconds to rest when that happens
decoy_until = 0                 # time.time() before which no new comic is started


def is_decoy(data):
    """Batcave's placeholder pages: grey horizontal stripes sent instead of the artwork (after a lot of
    downloads in a row). Rows barely change across, but differ from each other. Same as Longbox's
    Grab.java: on 678 real comics placeholders score 2.4-4.5 across a row, real pages over 9."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data)).convert("L")
        im = im.resize((240, max(16, round(240 * im.height / im.width))), Image.BILINEAR)
    except Exception:
        return False
    w, h = im.size
    px = list(im.tobytes())
    within, means = 0.0, []
    for y in range(h):
        row = px[y * w:(y + 1) * w]
        m = sum(row) / w
        means.append(m)
        within += (sum((v - m) ** 2 for v in row) / w) ** 0.5
    big = sum(means) / h
    return within / h < 9 and (sum((v - big) ** 2 for v in means) / h) ** 0.5 > 10


def decoy_pages(pages):
    """How many of up to 6 sampled pages (not the cover) are placeholders, and how many were checked."""
    n = len(pages)
    pick = sorted({min(n - 1, max(1, k * (n - 1) // 6)) for k in range(1, 7)}) if n > 1 else []
    return sum(1 for i in pick if is_decoy(pages[i][1])), len(pick)


def wait_for_batcave():
    """After placeholder pages, rest before starting the next comic."""
    while time.time() < decoy_until:
        detail(f"   Batcave is sending placeholder pages: waiting {int(decoy_until - time.time())} s")
        time.sleep(min(15, max(1, decoy_until - time.time())))


def drop_ad_pages(pages):
    """pages: [(ext, bytes), ...] in order. The same list without ad pages at the start or end."""
    if len(pages) < 5:
        return pages
    n = len(pages)
    drop = set()
    for i in (0, n - 2, n - 1):
        name = ad_page(pages[i][1])
        if name:
            drop.add(i)
            detail(f"   left out page {i + 1} (the {name} ad)")
    return [p for i, p in enumerate(pages) if i not in drop]


def save_cbz(results, save_path):
    valid_pages = [p for p in results if p[1] is not None]
    if not valid_pages:
        return False, "No valid images downloaded"
    bad, looked = decoy_pages(valid_pages)
    if bad >= 2 or (looked == 1 and bad == 1):
        global decoy_until
        decoy_until = time.time() + DECOY_PAUSE
        return False, f"{DECOY_WHY} ({bad} of {looked} pages checked). It does this after a lot of downloads in a row."
    valid_pages = drop_ad_pages(valid_pages)
    os.makedirs(os.path.dirname(save_path) or ".", exist_ok=True)
    tmp_path = save_path + ".part"          # so a cancelled download never looks finished
    width = max(3, len(str(len(valid_pages))))     # 4 digits for joined TPBs over 999 pages
    fields = dict(SERIES_INFO)
    fields.update(_INFO_FOR.pop(_key(save_path), {}))
    with zipfile.ZipFile(tmp_path, "w") as archive:
        for idx, (ext, content) in enumerate(valid_pages):
            archive.writestr(f"{str(idx + 1).zfill(width)}{ext}", content)
        if fields.get("Series") or fields.get("Title"):
            archive.writestr("ComicInfo.xml", comic_info_xml(fields, len(valid_pages)))
    os.replace(tmp_path, save_path)
    missing = len([p for p in results if p[1] is None])
    note = f", {missing} missing" if missing else ""
    return True, f"Pages: {len(valid_pages)}{note}"


def retry_in_browser(results, urls, reader_url, context):
    """Pages plain HTTP couldn't get are fetched through Chrome itself (main thread only)."""
    refs = _referers(reader_url, urls)
    failed = [i for i, r in enumerate(results) if r[1] is None]
    for n, i in enumerate(failed, 1):
        detail(f"Browser retry {n}/{len(failed)}")
        results[i] = download_with_browser(context, urls[i], refs[i])
    return results


def collect_parts(page, reader_urls, first_load=False):
    """Image links for one comic that may be split into parts on Batcave ("(Part 1)", "(Part 2)"...).
    Returns (urls, referers) with every part's pages in order."""
    if isinstance(reader_urls, str):
        reader_urls = [reader_urls]
    urls, refs = [], []
    for n, reader in enumerate(reader_urls, 1):
        detail(f"   part {n}/{len(reader_urls)}: {reader}" if len(reader_urls) > 1 else f"   {reader}")
        part = collect_image_urls(page, reader, first_load)
        first_load = False
        if not part:
            raise ValueError("No image URLs found" + (f" in part {n}" if len(reader_urls) > 1 else ""))
        urls += part
        refs += [reader] * len(part)
    return urls, refs


def combine_cbz(part_paths, save_path):
    """Join already-downloaded part files into one .cbz (pages renumbered in order)."""
    os.makedirs(os.path.dirname(save_path) or ".", exist_ok=True)
    tmp_path = save_path + ".part"
    n = 0
    with zipfile.ZipFile(tmp_path, "w") as out:
        for p in part_paths:
            with zipfile.ZipFile(p) as z:
                for name in sorted(z.namelist()):
                    if name.endswith("/"):
                        continue
                    n += 1
                    out.writestr(f"{str(n).zfill(4)}{os.path.splitext(name)[1]}", z.read(name))
    os.replace(tmp_path, save_path)
    return n


def download_issue(reader_url, save_path, page, context, user_agent, first_load=False, again=True):
    """Download one issue from its reader link into a .cbz at save_path.
    Returns (ok, info) where info is e.g. "Pages: 25" or an error message."""
    wait_for_batcave()
    try:
        urls, refs = collect_parts(page, reader_url, first_load)
    except PWTimeout:
        return False, "Reader never loaded"
    except ValueError as e:
        return False, str(e)
    detail(f"Downloading {len(urls)} pages...")
    results = fetch_pages(urls, refs, make_session(context, user_agent))
    detail(f"Fast download: {sum(1 for r in results if r[1] is not None)}/{len(urls)} OK")
    ok, info = save_cbz(retry_in_browser(results, urls, refs, context), save_path)
    if not ok and again and info.startswith(DECOY_WHY):     # rest, then load the reader again once
        detail(f"   {info} Waiting, then trying it again.")
        return download_issue(reader_url, save_path, page, context, user_agent, first_load, again=False)
    return ok, info


class Pipeline:
    """Overlaps work: while one issue's images download in the background, Chrome is
    already collecting the next issue's image links."""

    def __init__(self, context, user_agent, on_done, ahead=2):
        self.context, self.user_agent, self.on_done = context, user_agent, on_done
        self.ex = ThreadPoolExecutor(max_workers=ahead)
        self.ahead = ahead
        self.jobs = []          # (label, reader_url, save_path, urls, future, started)

    def add(self, label, reader_url, save_path, page, first_load=False):
        """Collect the image links now (needs Chrome), download them in the background.
        Returns False if the issue failed before downloading started."""
        wait_for_batcave()
        try:
            urls, refs = collect_parts(page, reader_url, first_load)
        except PWTimeout:
            self.on_done(label, False, "Reader never loaded")
            return False
        except ValueError as e:
            self.on_done(label, False, str(e))
            return False
        session = make_session(self.context, self.user_agent)
        fut = self.ex.submit(fetch_pages, urls, refs, session)
        self.jobs.append((label, refs, save_path, urls, fut, time.time()))
        # don't run too far ahead of the downloads
        while len([j for j in self.jobs if not j[4].done()]) >= self.ahead:
            time.sleep(0.1)
        self.finish(wait=False)
        return True

    def finish(self, wait=True):
        """Save every finished download (all of them if wait=True)."""
        still = []
        for job in self.jobs:
            label, reader_url, save_path, urls, fut, started = job
            if not fut.done() and not wait:
                still.append(job)
                continue
            try:
                results = fut.result()
                results = retry_in_browser(results, urls, reader_url, self.context)
                ok, info = save_cbz(results, save_path)
                if not ok and info.startswith(DECOY_WHY):       # rest, then fetch the same pages once more
                    detail(f"   {label}: {info} Waiting, then trying it again.")
                    wait_for_batcave()
                    results = fetch_pages(urls, reader_url, make_session(self.context, self.user_agent))
                    ok, info = save_cbz(retry_in_browser(results, urls, reader_url, self.context), save_path)
            except Exception as e:
                ok, info = False, f"Download error: {e}"
            if ok:
                info = f"{info}, {time.time() - started:.0f}s"
            self.on_done(label, ok, info)
        self.jobs = still

    def close(self):
        self.finish(wait=True)
        self.ex.shutdown(wait=True)


def process_issue(issue_num, series_id, start_issue_id, page, context, user_agent, first_load, pipeline=None,
                  reader_url=None):
    issue_padded = str(issue_num).zfill(3)
    final_dir = os.path.join(FINAL_ROOT, SUB_PATH, FOLDER_NAME) if SUB_PATH else os.path.join(FINAL_ROOT, FOLDER_NAME)
    final_save_path = batch_path(final_dir, f"{FILENAME_PREFIX}_{issue_padded}{ARCHIVE_EXT}", issue_num, END_ISSUE)

    if os.path.exists(final_save_path):
        return True, f"Skipping {issue_num} (already downloaded)"

    if reader_url:
        active_url = reader_url
    else:                             # old way: assume IDs count up by one (not always true)
        issue_id = start_issue_id + (issue_num - START_ISSUE)
        active_url = f"{SITE_URL}/reader/{series_id}/{issue_id}"
    new_issue_log()
    print(f"Issue {issue_num} of {END_ISSUE}...")

    note_comic(final_save_path, Number=str(issue_num))
    if pipeline:
        pipeline.add(issue_num, active_url, final_save_path, page, first_load)
        return True, None            # reported when its download finishes
    ok, info = download_issue(active_url, final_save_path, page, context, user_agent, first_load)
    if ok:
        return True, f"Issue {issue_num} saved ({info})"
    return False, f"Error: {info} for issue {issue_num}"


STOP_REQUESTED = False   # the app window sets this to stop after the current issue


class BrowserError(Exception):
    """Chrome couldn't be found or connected to. The message says what to do."""


@contextlib.contextmanager
def browser_session():
    """Open (or reuse) the scraper's Chrome and yield (page, context, user_agent)."""
    if ANDROID_BROWSER is not None:
        with ANDROID_BROWSER() as session:
            yield session
        return
    with sync_playwright() as p:
        if USE_MY_CHROME:
            # Attach to the scraper Chrome window, starting it first if it isn't open
            browser = None
            try:
                browser = p.chromium.connect_over_cdp(f"http://localhost:{DEBUG_PORT}")
            except Exception:
                exe = browser_path()
                if not exe:
                    raise BrowserError("Couldn't find Google Chrome or Microsoft Edge. Install Chrome, "
                                       "or set its location in Settings.")
                if HIDE_CHROME:
                    detail("Starting Chrome in the background...")
                else:
                    print("Opening Chrome... if you see a 'verify you are human' check, click it.")
                args = [exe, f"--remote-debugging-port={DEBUG_PORT}",
                        f"--user-data-dir={profile_path()}",
                        # keep pages running at full speed even though the window isn't visible
                        "--disable-backgrounding-occluded-windows",
                        "--disable-renderer-backgrounding",
                        "--disable-background-timer-throttling",
                        "--no-first-run", "--no-default-browser-check"]
                if HIDE_CHROME:
                    args += ["--window-position=-32000,-32000", "--window-size=1280,900"]
                subprocess.Popen(args + [SITE_URL + "/"])
                for _ in range(30):
                    time.sleep(1)
                    try:
                        browser = p.chromium.connect_over_cdp(f"http://localhost:{DEBUG_PORT}")
                        break
                    except Exception:
                        pass
                if browser is None:
                    raise BrowserError("Chrome opened but the script couldn't connect. "
                                       "Close ALL Chrome windows and try again.")
            context = browser.contexts[0]
        else:
            browser = p.chromium.launch(channel="chrome", headless=HEADLESS,
                                        args=["--disable-blink-features=AutomationControlled"])
            context = browser.new_context(viewport={"width": 1280, "height": 900})

        page = context.new_page()
        set_chrome_visible(page, False)
        user_agent = page.evaluate("navigator.userAgent")
        try:
            yield page, context, user_agent
        finally:
            try:
                page.close()   # leaves your Chrome window open
            except Exception:
                pass
            if not USE_MY_CHROME:
                browser.close()


READER_LINKS_JS = r"""
(sid) => {
  // issue links on the reader page itself (e.g. a table-of-contents list) and the series page link
  const issues = [...document.querySelectorAll(`a[href*="/reader/${sid}/"]`)]
      .map(a => [a.textContent.replace(/\s+/g, ' ').trim(), a.href]).filter(([t]) => /#\s*\d|issue/i.test(t));
  const series = [...document.querySelectorAll('a[href]')]
      .map(a => a.href).find(h => new RegExp(`/${sid}-[^/]+\\.html`).test(h));
  return {issues, series: series ? series.split('#')[0] : null};
}
"""


def series_entries(page, series_id, start_url, first_load, complete=False):
    """Every issue Batcave lists for the series that start_url belongs to, as issue_map() data,
    or None if the list can't be read. complete=True prefers the full series page over any
    issue list shown on the reader page itself."""
    import readinglist as R          # shares the series-page reader with reading lists
    global SERIES_INFO
    series_url = series_page_url(start_url)
    if series_url:                   # they pasted the series page itself
        issues = R.batcave_series_issues(page, series_url, first_load)
        SERIES_INFO = series_info(R.SERIES_META.get(series_url.split("#")[0]), None, series_url.split("#")[0])
        return R.issue_map(issues) if issues else None
    page.goto(start_url, wait_until="domcontentloaded", timeout=60000)
    try:
        wait_for_reader(page, first_load)
    except PWTimeout:
        return None
    found = page.evaluate(READER_LINKS_JS, str(series_id))
    on_reader = found["issues"] if len(found["issues"]) > 1 else []
    issues = []
    if found["series"] and (complete or not on_reader):
        issues = R.batcave_series_issues(page, found["series"])
        SERIES_INFO = series_info(R.SERIES_META.get(found["series"].split("#")[0]), None, found["series"].split("#")[0])
    issues = issues or on_reader
    return R.issue_map(issues) if issues else None


# Collected editions on a series page: "Teen Titans (2003) _2017 Edition TPB 1 (Part 2)", "_Vol. 3",
# "_Omnibus", "Deluxe Edition Book 2" ... (Batcave splits big ones into ~100-page parts)
TRADE_RE = re.compile(r"\b(tpb|hc|hardcover|trade paperback|omnibus|compendium|deluxe|absolute|"
                      r"library edition|complete collection|collection|vol(?:ume)?\.?\s*\d+|book\s+\d+)\b", re.I)
TRADE_NUM_RE = re.compile(r"\b(tpb|hc|hardcover|omnibus|compendium|vol(?:ume)?\.?|book|collection)\s*#?\s*(\d+)\b", re.I)


def is_trade(name):
    return bool(TRADE_RE.search(name or ""))


def trade_number(name):
    """'2017 Edition TPB 3' -> 3; an unnumbered trade -> None."""
    m = TRADE_NUM_RE.search(name or "")
    return int(m.group(2)) if m else None


def tidy_trade_name(name):
    """'_2017 Edition TPB 1' -> '2017 Edition TPB 01' (no stray '_', and TPB 2 sorts before TPB 10)."""
    name = name.strip().lstrip("_").strip()
    return TRADE_NUM_RE.sub(lambda m: m.group(0)[:m.start(2) - m.start(0)] + m.group(2).zfill(2), name)


def all_issue_files(bc, what="both"):
    """Everything in a series, in a sensible order, with file names: issues by number, then annuals,
    then trades (TPBs, HCs, omnibuses) by number, then other named entries (specials).
    what: "both" = everything, "issues" = all but the trades, "trades" = only the trades.
    Returns (label, stem, href, old_stem): label starts with "#", "Annual #", "Trade: " or is a name.
    A comic Batcave splits into parts ("(Part 1)", "(Part 2)"...) becomes one item with all part links.
    old_stem is the name an earlier version used, so files downloaded then aren't fetched again."""
    import readinglist as R

    def num_key(n):
        m = re.match(r"(\d+)(.*)", n)
        return (0, int(m.group(1)), m.group(2)) if m else (1, 0, n)

    def natural(t):                                   # "Vol 2" before "Vol 10"
        return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", t)]

    out, seen = [], set()

    def add(label, stem, hrefs, old_stem=None):
        stem = R.safe_filename(stem)
        if stem.lower() in seen:                       # two entries with the same name
            stem = f"{stem} ({hrefs[0].rstrip('/').split('/')[-1]})"
        seen.add(stem.lower())
        out.append((label, stem, hrefs if len(hrefs) > 1 else hrefs[0],
                    R.safe_filename(old_stem) if old_stem else stem))

    def grouped(entries, key):
        groups = {}
        for e in entries:
            groups.setdefault(key(e), []).append(e)
        return [(k, [e["href"] for e in sorted(es, key=lambda e: e.get("part") or 0)])
                for k, es in groups.items()]

    regular = [e for e in bc["entries"] if e["explicit"] and not e["annual"]]
    annuals = [e for e in bc["entries"] if e["explicit"] and e["annual"]]
    if what != "trades":
        for n, hrefs in sorted(grouped(regular, lambda e: e["num"]), key=lambda g: num_key(g[0])):
            add(f"#{n}", f"{FILENAME_PREFIX}_{n.zfill(3) if n.isdigit() else n}", hrefs)
        for n, hrefs in sorted(grouped(annuals, lambda e: e["num"]), key=lambda g: num_key(g[0])):
            add(f"Annual #{n}", f"{FILENAME_PREFIX}_Annual_{n.zfill(2) if n.isdigit() else n}", hrefs)

    # the series name every entry starts with, e.g. "L.E.G.I.O.N. " or "Uncanny X-Men (1963) "
    titles = [e["title"] for e in bc["entries"]]
    common = os.path.commonprefix(titles) if len(titles) > 1 else ""
    common = common[:common.rfind(" ") + 1] if " " in common else ""

    def short_name(t):
        rest = t[len(common):].strip() if common and t.startswith(common) else t
        if rest == t and re.match(r"^.+?\(\d{4}[^)]*\)", t):        # "Series (1987) Something"
            rest = t.split(")", 1)[1].strip()
        return R.PART_RE.sub("", rest).strip() or R.PART_RE.sub("", t).strip() or t

    named = grouped([e for e in bc["entries"] if not e["explicit"]], lambda e: short_name(e["title"]))
    trades = [(rest, hrefs) for rest, hrefs in named if is_trade(rest)]
    others = [(rest, hrefs) for rest, hrefs in named if not is_trade(rest)]
    if what != "issues":
        for rest, hrefs in sorted(trades, key=lambda g: natural(tidy_trade_name(g[0]))):
            name = tidy_trade_name(rest)
            add(f"Trade: {name}", f"{FILENAME_PREFIX} - {name}", hrefs, old_stem=f"{FILENAME_PREFIX} - {rest}")
    if what != "trades":
        for rest, hrefs in sorted(others, key=lambda g: natural(g[0])):
            add(rest, f"{FILENAME_PREFIX} - {rest}", hrefs)
    return out


def parts_by_number(entries):
    """{issue number: reader link}, or a list of links in order if Batcave split it into parts."""
    groups = {}
    for e in entries:
        groups.setdefault(e["num"], []).append(e)
    out = {}
    for num, es in groups.items():
        parted = [e for e in es if e.get("part")]
        out[num] = [e["href"] for e in sorted(parted, key=lambda e: e["part"])] if len(parted) > 1 else es[0]["href"]
    return out


def issue_links_for_range(page, series_id, start_url, first_load):
    """Batcave's issue IDs don't always count up by one (Uncanny X-Men #1 is 39016, #2 is 39018),
    so read the real issue list and pick issues by number. Returns {file_number: reader_url}
    and a list of issue numbers that aren't on Batcave, or (None, None) if the list can't be read."""
    bc = series_entries(page, series_id, start_url, first_load)
    if not bc:
        return None, None
    entries = [e for e in bc["entries"] if e["explicit"]]
    if series_page_url(start_url):
        # series page: the boxes are real issue numbers, "1 to 10" = issues #1-#10
        by_num = parts_by_number([e for e in entries if not e["annual"]])
        links = {n: by_num[str(n)] for n in range(START_ISSUE, END_ISSUE + 1) if str(n) in by_num}
        missing = [f"#{n}" for n in range(START_ISSUE, END_ISSUE + 1) if str(n) not in by_num]
        detail(f"   Read {len(entries)} issues from Batcave's series page")
        return links, missing
    start_id = start_url.split("#")[0].split("?")[0].rstrip("/").split("/")[-1]
    start = next((e for e in entries if e["href"].rstrip("/").split("/")[-1] == start_id), None)
    if not start or not re.fullmatch(r"\d+", start["num"]):
        return None, None
    by_num = parts_by_number([e for e in entries if e["annual"] == start["annual"]])
    first_num = int(start["num"])
    links, missing = {}, []
    for k in range(END_ISSUE - START_ISSUE + 1):
        n = str(first_num + k)
        if n in by_num:
            links[START_ISSUE + k] = by_num[n]
        else:
            missing.append(f"#{n}")
    detail(f"   Read {len(entries)} issues from Batcave's list; starting at issue #{first_num}")
    return links, missing


def merge_downloaded_parts(folder, stem, count, save_path):
    """Earlier versions saved each part separately ("book1 - 1 (Part 1).cbz" ...). If all of them
    are there, join them into one file without downloading again, then remove the parts."""
    parts = [os.path.join(folder, f"{stem} (Part {n}){ARCHIVE_EXT}") for n in range(1, count + 1)]
    if not all(os.path.exists(p) for p in parts):
        return False
    pages = combine_cbz(parts, save_path)
    for p in parts:
        os.remove(p)
    print(f"Joined {count} parts into {os.path.basename(save_path)} ({pages} pages)")
    return True


def _series_dir():
    return os.path.join(FINAL_ROOT, SUB_PATH, FOLDER_NAME) if SUB_PATH else os.path.join(FINAL_ROOT, FOLDER_NAME)


def _issue_int(label):
    m = re.search(r"-?\d+", label or "")
    return max(1, int(m.group())) if m else 1


def run_all(page, series_id, pipeline, what="both", trade_range=None):
    """Download a series' entries: what="both" everything, "issues" all but the trades,
    "trades" only the trades (TPBs, HCs, omnibuses), with trade_range=(first, last) picking
    trades by number (TPB 1 to TPB 3)."""
    final_dir = os.path.join(FINAL_ROOT, SUB_PATH, FOLDER_NAME) if SUB_PATH else os.path.join(FINAL_ROOT, FOLDER_NAME)
    try:
        bc = series_entries(page, series_id, START_URL, True, complete=True)
        if not bc:
            problem("Couldn't read this series' issue list from Batcave. Untick 'every issue' and use a range instead.")
            return
        files = all_issue_files(bc, what)
        if what == "trades":
            if not files:
                problem("Batcave doesn't list any trades (TPBs, HCs, omnibuses) on this series' page. "
                        "Search for the trade's own name: some are listed as a series of their own.")
                return
            if trade_range:
                lo, hi = trade_range
                files = [f for f in files if (trade_number(f[0]) or 0) and lo <= trade_number(f[0]) <= hi]
                if not files:
                    problem(f"No trades numbered {lo} to {hi} here. Tick 'every one' to see what there is.")
                    return
        kinds = {"issues": sum(1 for f in files if f[0].startswith("#")),
                 "annuals": sum(1 for f in files if f[0].startswith("Annual")),
                 "trades": sum(1 for f in files if f[0].startswith("Trade: ")),
                 "others (specials)": sum(1 for f in files if not f[0].startswith(("#", "Annual", "Trade: ")))}
        print(f"Getting {len(files)} entries from Batcave: " + ", ".join(f"{v} {k}" for k, v in kinds.items() if v))
        for f in files:
            if f[0].startswith("Trade: ") and isinstance(f[2], list):
                detail(f"   {f[0][7:]}: {len(f[2])} parts, joined into one file")
        skipped, first, merged = 0, False, 0
        top = max([_issue_int(f[0]) for f in files if f[0].startswith("#")] + [len(files)])
        if what != "trades":
            tidy_into_batches(final_dir, top)
        for n, (label, stem, href, old_stem) in enumerate(files, 1):
            if STOP_REQUESTED:
                print("Stopped by user")
                break
            # issues by their number; annuals, trades and specials get a folder each
            # (when you only get trades, they go straight in the comic's folder)
            if label.startswith("#"):
                extra = ""
            elif label.startswith("Annual"):
                extra = "Annuals"
            elif label.startswith("Trade: "):
                extra = "" if what == "trades" else "Trades"
            else:
                extra = "Other"
            number = trade_number(label) or n if (label.startswith("Trade: ") and what == "trades") else _issue_int(label)
            path = batch_path(final_dir, stem + ARCHIVE_EXT, number, top, extra=extra)
            older = [batch_path(final_dir, old_stem + ARCHIVE_EXT, _issue_int(label), top, extra="Other"),
                     os.path.join(final_dir, old_stem + ARCHIVE_EXT)] if old_stem != stem else []
            if os.path.exists(path) or any(os.path.exists(p) for p in older):
                skipped += 1
                continue
            if isinstance(href, list) and (merge_downloaded_parts(final_dir, stem, len(href), path)
                                           or (old_stem != stem and merge_downloaded_parts(final_dir, old_stem, len(href), path))):
                merged += 1
                continue
            new_issue_log()
            print(f"[{n}/{len(files)}] {label}...")
            note_comic(path, **label_fields(label))
            pipeline.add(label, href, path, page, first)
        if merged:
            print(f"Joined {merged} comics from parts you'd already downloaded")
        if skipped:
            print(f"Skipped {skipped} already downloaded")
    finally:
        pipeline.close()
    print("Done")


def run():
    """Run a full scrape using the settings at the top of this file (or the ones the app set)."""
    global STOP_REQUESTED, SERIES_INFO
    STOP_REQUESTED = False
    SERIES_INFO = {}
    _INFO_FOR.clear()
    if "mangadex.org" in START_URL.lower():
        import mangadex                    # manga: uses MangaDex's own API, no browser needed
        mangadex.run()
        return
    if "weebcentral.com" in START_URL.lower():
        import weebcentral                 # manga: plain web pages, Chrome only if the site asks
        weebcentral.run()
        return
    print(f"Saving to: {os.path.join(FINAL_ROOT, SUB_PATH or '', FOLDER_NAME)}")

    try:
        kind, series_id, start_issue_id = parse_batcave_link(START_URL)
    except ValueError:
        print(f"That link doesn't look right: {START_URL}")
        print("   Paste a series page like https://batcave.biz/7303-action-comics-1938.html")
        print("   or an issue like https://batcave.biz/reader/9264/60124")
        return

    try:
        with browser_session() as (page, context, user_agent):
            def done(issue, ok, info):
                if ok:
                    print(f"Issue {issue} saved ({info})")
                else:
                    problem(f"Error: {info} for issue {issue}")
            pipeline = Pipeline(context, user_agent, done)
            what = COLLECTION if COLLECTION in ("issues", "trades", "both") else "issues"
            if what == "trades":
                run_all(page, series_id, pipeline, "trades",
                        None if ALL_ISSUES else (START_ISSUE, END_ISSUE))
                return
            if ALL_ISSUES:
                run_all(page, series_id, pipeline, what)
                return
            if what == "both":
                problem("'Issues and trades' needs 'Get every one' ticked. Getting the issues in your range.")
            tidy_into_batches(_series_dir(), END_ISSUE)
            links, missing = issue_links_for_range(page, series_id, START_URL, True)
            if not SERIES_INFO:
                SERIES_INFO = {"Series": FOLDER_NAME}
            if links is None and kind == "series":
                problem("Couldn't read the issue list from that series page.")
                return
            if links is None:
                problem("Couldn't read this series' issue list from Batcave, so counting issue IDs up by one. "
                        "Some series skip IDs, so check that the issues are the right ones.")
            elif missing:
                problem(f"Not on Batcave: {', '.join(missing)}")
            first = links is None
            try:
                for issue in range(START_ISSUE, END_ISSUE + 1):
                    if STOP_REQUESTED:
                        print("Stopped by user")
                        break
                    if links is not None and issue not in links:
                        continue
                    ok, result = process_issue(issue, series_id, start_issue_id, page, context, user_agent,
                                               first, pipeline, reader_url=(links or {}).get(issue))
                    if result:
                        (print if ok else problem)(result)
                    first = False
            finally:
                pipeline.close()          # finish the downloads still running
    except BrowserError as e:
        print(str(e))
        return
    print("Done")


if __name__ == "__main__":
    run()
