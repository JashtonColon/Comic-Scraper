"""Site rules: the parts of Batcave, MangaDex and WeebCentral that change (addresses, which links on
a reader page are the pages), kept in rules/sites.json in this repository. When a site moves or
changes, editing that one file fixes Comic Scraper (PC and Android) and Longbox, with no new release.

The apps fetch it from GitHub when they start and keep the last good copy. It is data only: every
value is checked (addresses must be https, patterns must compile) and anything wrong is ignored, so
a bad edit falls back to the built-in rules below. Keep DEFAULTS and rules/sites.json the same."""
import json
import os
import re
import threading

URL = "https://raw.githubusercontent.com/JashtonColon/Comic-Scraper/main/rules/sites.json"
FORMAT = 1

DEFAULTS = {
    "format": 1,
    "updated": "2026-12-27",
    "notice": "",
    "batcave": {
        "site": "https://batcave.biz",
        "hosts": ["batcave.biz"],
        "pageImage": "batcave",
        "pageLinksIgnore": "android-chrome|apple-touch|favicon|/logo|/icons?/|/static/",
        "searchPages": 10,
    },
    "mangadex": {"api": "https://api.mangadex.org", "site": "https://mangadex.org"},
    "weebcentral": {"site": "https://weebcentral.com"},
    "leagueofcomicgeeks": {"site": "https://leagueofcomicgeeks.com"},
    "comicbookreadingorders": {"site": "https://comicbookreadingorders.com"},
}

_current = json.loads(json.dumps(DEFAULTS))
_source = "built in"
_lock = threading.Lock()


def _site(v):
    return isinstance(v, str) and re.fullmatch(r"https://[a-z0-9.-]+\.[a-z]{2,}", v.strip().rstrip("/"), re.I) and v.strip().rstrip("/")


def _host(v):
    return isinstance(v, str) and re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", v.strip(), re.I) and v.strip().lower()


def _pattern(v):
    if not isinstance(v, str) or len(v) > 300:
        return None
    try:
        re.compile(v)
        return v
    except re.error:
        return None


def clean(raw):
    """The usable rules from a downloaded file: DEFAULTS with each valid value replaced. None if it isn't a rules file."""
    if not isinstance(raw, dict) or raw.get("format") != FORMAT:
        return None
    out = json.loads(json.dumps(DEFAULTS))
    if isinstance(raw.get("updated"), str):
        out["updated"] = raw["updated"][:40]
    if isinstance(raw.get("notice"), str):
        out["notice"] = raw["notice"].strip()[:300]
    b = raw.get("batcave") if isinstance(raw.get("batcave"), dict) else {}
    if _site(b.get("site")):
        out["batcave"]["site"] = _site(b["site"])
    if isinstance(b.get("hosts"), list):
        hosts = [h for h in (_host(x) for x in b["hosts"][:10]) if h]
        if hosts:
            out["batcave"]["hosts"] = hosts
    host = out["batcave"]["site"].split("//")[1]
    if host not in out["batcave"]["hosts"]:
        out["batcave"]["hosts"].insert(0, host)
    if isinstance(b.get("pageImage"), str) and re.fullmatch(r"[\w.-]{2,40}", b["pageImage"]):
        out["batcave"]["pageImage"] = b["pageImage"]
    if _pattern(b.get("pageLinksIgnore")):
        out["batcave"]["pageLinksIgnore"] = b["pageLinksIgnore"]
    if isinstance(b.get("searchPages"), int) and 1 <= b["searchPages"] <= 30:
        out["batcave"]["searchPages"] = b["searchPages"]
    for name, keys in (("mangadex", ("api", "site")), ("weebcentral", ("site",)), ("leagueofcomicgeeks", ("site",)),
                       ("comicbookreadingorders", ("site",))):
        part = raw.get(name) if isinstance(raw.get(name), dict) else {}
        for k in keys:
            if _site(part.get(k)):
                out[name][k] = _site(part[k])
    return out


def current():
    return _current


def source():
    return _source


def cache_file():
    import scraper as S
    return os.path.join(S.APP_DATA, "sites.json")


def apply(r, where):
    """Use these rules everywhere."""
    global _current, _source
    with _lock:
        _current, _source = r, where
    import scraper, mangadex, weebcentral, search
    scraper.SITE_URL = r["batcave"]["site"]
    mangadex.API = r["mangadex"]["api"]
    weebcentral.SITE = r["weebcentral"]["site"]
    search.BATCAVE_PAGES = r["batcave"]["searchPages"]


def load_cached():
    """The last rules fetched from GitHub, if there are any (else the built-in ones)."""
    try:
        with open(cache_file(), encoding="utf-8") as f:
            r = clean(json.load(f))
        if r:
            apply(r, "saved copy from " + r.get("updated", "?"))
            return True
    except (OSError, ValueError):
        pass
    apply(json.loads(json.dumps(DEFAULTS)), "built in")
    return False


def refresh(timeout=6):
    """Fetch the rules from GitHub. Returns a short line saying what happened."""
    import requests
    try:
        resp = requests.get(URL, timeout=timeout, headers={"Cache-Control": "no-cache"})
        if resp.status_code != 200:
            return f"Couldn't get the site rules from GitHub (error {resp.status_code}); using the {_source} ones."
        r = clean(resp.json())
        if not r:
            return "The site rules on GitHub aren't valid; using the " + _source + " ones."
        os.makedirs(os.path.dirname(cache_file()), exist_ok=True)
        with open(cache_file(), "w", encoding="utf-8") as f:
            json.dump(r, f, indent=1)
        apply(r, "GitHub, " + r.get("updated", "?"))
        return f"Site rules from GitHub ({r.get('updated', '?')})."
    except Exception as e:
        return f"Couldn't get the site rules from GitHub ({type(e).__name__}); using the {_source} ones."


def js():
    """What the page scripts need, as their argument."""
    b = _current["batcave"]
    return {"image": b["pageImage"], "ignore": b["pageLinksIgnore"]}


def check_sites(timeout=12):
    """A quick look at each site: [(name, ok, what happened)]. Batcave and WeebCentral often ask a
    browser to prove it's a person; that counts as working (the app's browser handles it)."""
    import time
    import requests
    import scraper as S
    r = _current
    ua = {"User-Agent": getattr(S, "USER_AGENT", None) or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
    out = []

    def timed(name, fn):
        t = time.time()
        try:
            ok, what = fn()
        except requests.exceptions.ConnectionError:
            ok, what = False, "can't be reached (the site may be down, or blocked on this network)"
        except requests.exceptions.Timeout:
            ok, what = False, f"didn't answer within {timeout} seconds"
        except Exception as e:
            ok, what = False, f"{type(e).__name__}: {e}"
        out.append((name, ok, f"{what} ({time.time() - t:.1f} s)"))

    def page(url):
        resp = requests.get(url, headers=ua, timeout=timeout, allow_redirects=True)
        text = resp.text[:20000].lower()
        challenge = "/_c?t=" in resp.url or "just a moment" in text or "verify you are human" in text or "cf-chl" in text
        if resp.status_code in (403, 503) or challenge:
            return True, "up; it asks the browser to verify you're human, which the app's browser handles"
        if resp.status_code >= 400:
            return False, f"answered with error {resp.status_code}"
        return True, "up"

    timed("Batcave", lambda: page(r["batcave"]["site"] + "/"))

    def md():
        resp = requests.get(r["mangadex"]["api"] + "/manga", params={"title": "one piece", "limit": 1}, headers=ua, timeout=timeout)
        if resp.status_code != 200:
            return False, f"its API answered with error {resp.status_code}"
        return (True, "up") if resp.json().get("data") else (False, "its API answered, but found nothing")
    timed("MangaDex", md)
    timed("WeebCentral", lambda: page(r["weebcentral"]["site"] + "/"))
    timed("League of Comic Geeks", lambda: page(r["leagueofcomicgeeks"]["site"] + "/"))
    timed("Comic Book Reading Orders", lambda: page(r["comicbookreadingorders"]["site"] + "/"))
    out.append(("Site rules", True, f"from {_source}" + (f". Notice: {r['notice']}" if r.get("notice") else "")))
    return out


def check_text(results):
    return "\n".join(f"{'OK  ' if ok else 'PROBLEM'}  {name}: {what}" for name, ok, what in results)
