"""Shares your comics folder with phones on the same Wi-Fi as an OPDS library, the kind Longbox
(Get comics > Connect a library), Komga clients and most comic apps can browse and download from.

Read-only: it lists comics and sends them, and never accepts uploads or changes anything.
Only files inside the comics folder can be reached. Anyone on your Wi-Fi who knows the address
can browse it while sharing is on, so turn it off on public networks.

Each series folder (with its "001-100", "Annuals", "Trades" subfolders folded in) is one entry.
Entries carry the series folder and file name, so Longbox saves them into Comics/<series>."""
import html
import os
import re
import socket
import threading
import time
import urllib.parse
import zipfile
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

PORT = 8137
COMIC_EXT = (".cbz", ".cbr", ".cbt", ".cb7", ".pdf", ".epub")
MIME = {".cbz": "application/vnd.comicbook+zip", ".cbr": "application/vnd.comicbook-rar", ".cbt": "application/x-cbt",
        ".cb7": "application/x-cb7", ".pdf": "application/pdf", ".epub": "application/epub+zip"}
# folders the app makes inside a series: "001-100", "0101-0200", "Annuals", "Trades", "Other", "Oneshots"
INNER = re.compile(r"^(\d{1,5}\s*-\s*\d{1,5}|annuals|trades|other|oneshots)$", re.I)
IMAGE = re.compile(r"\.(jpe?g|png|webp|gif|avif)$", re.I)
NS = 'xmlns="http://www.w3.org/2005/Atom" xmlns:opds="http://opds-spec.org/2010/catalog" xmlns:lb="https://longbox.local/ns"'


def natural(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def lan_address():
    """This PC's address on the local network (no traffic is sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class Library:
    """The comics under root, grouped by series folder. Rescanned at most every 20 seconds."""

    def __init__(self, root):
        self.root = os.path.realpath(root)
        self._at, self._series = 0, {}

    def series(self):
        if time.time() - self._at < 20:
            return self._series
        out = {}
        for d, dirs, files in os.walk(self.root):
            dirs[:] = [x for x in dirs if not x.startswith(".")]
            comics = [f for f in files if f.lower().endswith(COMIC_EXT) and not f.startswith(".")]
            if not comics:
                continue
            home = d
            while home != self.root and INNER.match(os.path.basename(home)):
                home = os.path.dirname(home)
            rel = os.path.relpath(home, self.root).replace(os.sep, "/")
            out.setdefault(rel, []).extend(os.path.join(d, f) for f in comics)
        for rel in out:
            out[rel].sort(key=lambda p: natural(os.path.basename(p)))
        self._series, self._at = out, time.time()
        return out

    def safe(self, rel):
        """A path inside root, or None."""
        p = os.path.realpath(os.path.join(self.root, *[x for x in rel.split("/") if x not in ("", ".", "..")]))
        return p if p == self.root or p.startswith(self.root + os.sep) else None


def q(path):
    return urllib.parse.quote(path.replace(os.sep, "/"))


class Handler(BaseHTTPRequestHandler):
    lib = None
    server_version = "ComicScraperShare/1.0"

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype):
        b = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(b)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = urllib.parse.unquote(urllib.parse.urlparse(self.path).path)
        try:
            if path in ("/", ""):
                return self.send(200, self.home(), "text/html; charset=utf-8")
            if path in ("/opds", "/opds/"):
                return self.send(200, self.root_feed(), "application/atom+xml;profile=opds-catalog;kind=navigation")
            if path == "/opds/new":
                return self.send(200, self.new_feed(), "application/atom+xml;profile=opds-catalog;kind=acquisition")
            if path.startswith("/opds/s/"):
                return self.series_feed(path[len("/opds/s/"):])
            if path.startswith("/file/"):
                return self.file(path[len("/file/"):])
            if path.startswith("/cover/"):
                return self.cover(path[len("/cover/"):])
        except (ConnectionError, BrokenPipeError):
            return
        except Exception as e:
            return self.send(500, f"Error: {e}", "text/plain; charset=utf-8")
        self.send(404, "Not found", "text/plain")

    # ---- feeds ----
    def feed(self, fid, title, entries, kind="acquisition"):
        e = html.escape
        return (f'<?xml version="1.0" encoding="utf-8"?>\n<feed {NS}><id>{e(fid)}</id><title>{e(title)}</title>'
                f'<updated>{time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}</updated>'
                f'<link rel="start" href="/opds" type="application/atom+xml;profile=opds-catalog;kind=navigation"/>'
                + "".join(entries) + "</feed>")

    def root_feed(self):
        e = html.escape
        lib = self.lib.series()
        nav = 'type="application/atom+xml;profile=opds-catalog;kind=acquisition"'
        entries = [f'<entry><id>new</id><title>Newest downloads</title><content type="text">The 60 most recent</content><link rel="subsection" href="/opds/new" {nav}/></entry>']
        for rel in sorted(lib, key=natural):
            name = "Loose comics" if rel == "." else rel
            n = len(lib[rel])
            first = lib[rel][0]
            cover = f'<link rel="http://opds-spec.org/image/thumbnail" href="/cover/{q(os.path.relpath(first, self.lib.root))}" type="image/jpeg"/>' if first.lower().endswith(".cbz") else ""
            entries.append(f'<entry><id>s:{e(rel)}</id><title>{e(name)}</title><content type="text">{n} comic{"s" if n != 1 else ""}</content>'
                           f'{cover}<link rel="subsection" href="/opds/s/{q(rel)}" {nav}/></entry>')
        return self.feed("root", "Comic Scraper on this PC", entries, "navigation")

    def entry(self, path, rel_series):
        e = html.escape
        rel = os.path.relpath(path, self.lib.root)
        name, ext = os.path.splitext(os.path.basename(path))
        folder = "" if rel_series == "." else os.path.basename(rel_series)
        cover = f'<link rel="http://opds-spec.org/image/thumbnail" href="/cover/{q(rel)}" type="image/jpeg"/>' if ext.lower() == ".cbz" else ""
        return (f'<entry><id>f:{e(rel)}</id><title>{e(name)}</title><author><name>{e(folder or "Comics")}</name></author>'
                f'<lb:folder>{e(folder)}</lb:folder><lb:file>{e(os.path.basename(path))}</lb:file>{cover}'
                f'<link rel="http://opds-spec.org/acquisition" href="/file/{q(rel)}" type="{MIME.get(ext.lower(), "application/octet-stream")}" length="{os.path.getsize(path)}"/></entry>')

    def series_feed(self, rel):
        lib = self.lib.series()
        rel = rel.strip("/") or "."
        if rel not in lib:
            return self.send(404, "No such series", "text/plain")
        return self.send(200, self.feed("s:" + rel, "Loose comics" if rel == "." else rel, [self.entry(p, rel) for p in lib[rel]]),
                         "application/atom+xml;profile=opds-catalog;kind=acquisition")

    def new_feed(self):
        lib = self.lib.series()
        all_ = [(p, rel) for rel, ps in lib.items() for p in ps]
        all_.sort(key=lambda x: os.path.getmtime(x[0]), reverse=True)
        return self.feed("new", "Newest downloads", [self.entry(p, rel) for p, rel in all_[:60]])

    # ---- files ----
    def file(self, rel):
        p = self.lib.safe(rel)
        if not p or not os.path.isfile(p) or not p.lower().endswith(COMIC_EXT):
            return self.send(404, "Not found", "text/plain")
        size = os.path.getsize(p)
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(os.path.splitext(p)[1].lower(), "application/octet-stream"))
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + urllib.parse.quote(os.path.basename(p)))
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(p, "rb") as f:
            while True:
                b = f.read(1 << 16)
                if not b:
                    break
                self.wfile.write(b)

    def cover(self, rel):
        p = self.lib.safe(rel)
        if not p or not os.path.isfile(p) or not p.lower().endswith(".cbz"):
            return self.send(404, "Not found", "text/plain")
        with zipfile.ZipFile(p) as z:
            names = sorted((n for n in z.namelist() if IMAGE.search(n) and not n.startswith("__MACOSX")), key=natural)
            if not names:
                return self.send(404, "No pictures", "text/plain")
            data = z.read(names[0])
        ext = IMAGE.search(names[0]).group(1).lower()
        return self.send(200, data, "image/" + ("jpeg" if ext in ("jpg", "jpeg") else ext))

    def home(self):
        n = sum(len(v) for v in self.lib.series().values())
        addr = f"http://{self.headers.get('Host') or lan_address()}/opds"
        return (f"<!doctype html><meta name=viewport content='width=device-width'><title>Comic Scraper</title>"
                f"<body style='font:16px system-ui;max-width:34em;margin:2em auto;padding:0 1em'><h1>Comic Scraper on this PC</h1>"
                f"<p>{n} comics shared. In Longbox, go to <b>Get comics</b>, tap <b>Connect a library</b> and paste:</p>"
                f"<p style='font:20px monospace;background:#eee;padding:.6em'>{html.escape(addr)}</p></body>")


class Share:
    """Start and stop sharing. One at a time."""

    def __init__(self):
        self.httpd, self.thread, self.root, self.port = None, None, None, None

    @property
    def on(self):
        return self.httpd is not None

    def start(self, root, port=PORT):
        self.stop()
        os.makedirs(root, exist_ok=True)
        handler = type("H", (Handler,), {"lib": Library(root)})
        self.httpd = ThreadingHTTPServer(("0.0.0.0", port), handler)
        self.httpd.daemon_threads = True
        self.root, self.port = root, port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self.address()

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
        self.httpd = self.thread = None

    def address(self):
        return f"http://{lan_address()}:{self.port}/opds" if self.on else ""


if __name__ == "__main__":
    import sys
    s = Share()
    print("Sharing", sys.argv[1] if len(sys.argv) > 1 else ".", "at", s.start(sys.argv[1] if len(sys.argv) > 1 else "."))
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        s.stop()
