# Comic Scraper

Downloads comics from batcave.biz and manga from mangadex.org and weebcentral.com into `.cbz` files that open in Calibre, ComicsPlusPlus and other comic readers.

## Android

Download **ComicScraper-Android.apk** from the [Releases](../../releases) page on your phone and open it.
Android will ask you to allow installing apps from your browser: allow it once.

The Android app does everything the Windows one does (single series, reading lists, MangaDex,
WeebCentral) with its own built-in browser instead of Chrome. The first time you start a download it
asks to "manage all files", so it can save comics in a normal `Comics` folder that reader apps like
ComicScreen, Mihon or Perfect Viewer can open. If Batcave shows a "verify you are human" check, the
browser appears: tap the check and the app goes back by itself.

## Install

Download **ComicScraper-Setup.exe** from the [Releases](../../releases) page and run it.
You don't need Python. You only need Google Chrome or Microsoft Edge, and Edge comes with Windows.

> Windows may show "Windows protected your PC" because the app isn't signed.
> Click **More info → Run anyway**.

## Use

1. Open a comic's first issue on batcave.biz and copy the reader link (`https://batcave.biz/reader/9264/60124`).
2. Paste it into Comic Scraper, pick the issue range and a name, then click **Start**.
3. If a "verify you are human" check appears, click it once. The browser hides again by itself.

Comics are saved to `Documents\Comics` by default (change it with **Browse…**).
Big downloads are split into subfolders of 100 (`001-100`, `101-200`, ...; reading lists use `0001-0100`)
so folders open quickly. Change the number, or set 0 for one folder, in **Settings → Files per folder**.
Annuals and specials from **Get every one** go in `Annuals` and `Other`.

### Trades (TPBs)

Some Batcave series pages list the collected editions next to the single issues, often rescanned
with better images (Teen Titans (2003) has "_2017 Edition TPB 1 (Part 1)" and so on). Under **Get**,
pick **Trades (TPBs)**: the numbers then pick trades (TPB 1 to 3), or tick **Get every one** for all
of them. Batcave splits each trade into ~100-page parts; they're joined into one file per trade
(`TeenTitans - 2017 Edition TPB 01.cbz`). **Both** gets every issue and every trade (trades go in a
`Trades` folder).

## Updates

Both apps check for a new version when they start (turn it off in **Settings**, or use
**Check now** there). Pick **Update now**: on Windows it downloads the new installer, closes,
installs and reopens by itself; on Android it downloads the new app and opens Android's
install screen. You never need to come back to this page for a new version.

## Search

Don't have a link? Open the **Search** tab, type a name and pick the sites to look in (Batcave,
MangaDex, WeebCentral). Double-click a result (tap it on Android) and it fills in the link and folder
name on the Single series tab. Then set the issue numbers, or tick **Get every one**, and press Start.

## Manga

Paste a MangaDex title page (`https://mangadex.org/title/<id>/<name>`) or any chapter link into the
same box. The numbers are then chapter numbers (10 to 20 also gets 10.5), and **Get every one**
gets the whole manga. A chapter link uses that chapter's language and translation group where it can.
MangaDex has an official API, so no browser opens for manga.

WeebCentral works the same way: paste a series page (`https://weebcentral.com/series/<id>/<name>`)
or any chapter link. Its pages are plain web pages, so Chrome only opens if the site asks you to
verify you're human. Side stories and other unnumbered chapters go in an `Other` folder with **Get every one**.

## Reading lists

The **Reading list** tab downloads a whole reading order into one folder, numbered in order
(`0001 - The Man of Steel #1.cbz`, `0002 - ...`).

1. Paste a link:
   - a **Comic Book Reading Orders** page (e.g. `https://comicbookreadingorders.com/guides/jonathan-hickmans-marvel-2009-2015/`):
     any guide, event or character order without a Patreon tag. Some say "Read Infinity here" partway through; tick
     **Add linked events** to put that event's issues in their place (the list is then named "... (with events)" and
     gets its own folder, because everything after an event is numbered differently).
   - or a **League of Comic Geeks** list (e.g. `https://leagueofcomicgeeks.com/profile/magisterp/lists/20923/superman-post-crisis-1986-2002`),
   or tick **Or paste a list instead** and paste lines like `Superman #1-176, #0, #1m, Annual #1-12`
   (those are put in release order using League of Comic Geeks dates), or use a **JSON** list (see below).
2. **Load list**, then **Find on Batcave**. Orange rows are probable matches worth checking, red rows
   weren't found: double-click a row to pick another result, search again, or paste the series page.
   Untick **Get** to skip a series (collected editions like Omnibus/TP start unticked).
3. **Download all**. Already-downloaded issues are skipped, so you can stop and continue later.
   `Reading order.txt` and `Missing issues.txt` are written into the folder.

### JSON lists

Click **Open JSON file...**, or paste JSON into the paste box (on Android too). It loads right away, in the
order the JSON has. Entries can be written any of these ways, mixed in one list:

```json
{
  "name": "My reading order",
  "issues": [
    "Superman #1",
    "Superman #2-6, Annual #1",
    {"series": "Batman", "number": 1, "year": 2011},
    {"series": "Action Comics", "year": 1938, "issues": "584-600"}
  ]
}
```

`year` helps pick the right volume when a series has several. On a single issue it's the year the issue came
out; on a run of issues it's the year the series started. A plain list (`["Superman #1", ...]`), sections with
their own `issues`, and `{"Superman": "1-10", "Batman": [1, 2]}` work too. Without a `name`, the list is named
after the file.

## Site rules (rules/sites.json)

The parts of the sites that change (Batcave's address, which links on a reader page are the pages,
the MangaDex and WeebCentral addresses) live in `rules/sites.json` in this repository. Comic Scraper
(PC and Android) and Longbox fetch it from GitHub when they start and keep the last good copy, so when
a site moves or changes, **editing that one file on GitHub fixes all three apps, with no new release**.

- `batcave.site`: Batcave's address. If it moves, put the new one here and keep the old one in `batcave.hosts`, so pasted old links still work.
- `batcave.pageImage`: text every page picture's address contains (now `batcave`, from `img.batcave.biz`).
- `batcave.pageLinksIgnore`: a pattern for links in the reader's code that aren't pages (icons, logos).
- `batcave.searchPages`: how many search pages to read (10 results each).
- `mangadex.api`, `mangadex.site`, `weebcentral.site`, `leagueofcomicgeeks.site`, `comicbookreadingorders.site`: their addresses.
- `notice`: a message both apps show (e.g. "Batcave is down today"). Leave it "" for none.
- Change `updated` to today's date when you edit it.

It's data only: addresses must be `https://`, patterns must be valid, and anything wrong is ignored
(the app keeps the rest), so a bad edit can't break the apps. Keep `DEFAULTS` in `app/rules.py` (and
in Longbox's `assets/rules.js`) the same as this file; they're used when GitHub can't be reached.

**Check the sites** (main window; Settings on Android) takes a quick look at Batcave, MangaDex,
WeebCentral, League of Comic Geeks and Comic Book Reading Orders, to tell whether a problem is the site or the app.

## Comic details

Every comic saved has a `ComicInfo.xml` inside: series, issue number, year, publisher, writer, artist,
summary and the page it came from (manga also says it reads right to left). Comic readers like
Longbox, Komga, Kavita and ComicRack use it for sorting and to show the details.

## Share with your phone (Longbox)

Tick **Share with my phone (Wi-Fi)** at the bottom of the window. It shows an address like
`http://192.168.1.20:8137/opds`. In Longbox on your phone, go to **Get comics**, tap **Connect a library**
and paste it. Your comics folder shows up there, a series per folder; open one and tap **Download all**,
and they're saved into that series' folder on the phone.

The phone and PC need to be on the same Wi-Fi. The first time, Windows asks whether to let Comic Scraper
on the network: allow it on private networks. Sharing is read-only (nothing on the PC can be changed), and
only your comics folder can be reached, but anyone on your Wi-Fi can browse it while it's on, so turn it
off on public Wi-Fi. It stays on next time you open the app until you untick it.

## Project layout

```
app/            the program
  gui.py          the app window
  scraper.py      the engine that opens the reader and downloads pages
  readinglist.py  reading lists: Comic Book Reading Orders and League of Comic Geeks, Batcave matching, ordered downloads
  mangadex.py     manga from MangaDex (uses its API, no browser)
  weebcentral.py  manga from WeebCentral (plain web pages; Chrome only if the site asks)
  search.py       the Search tab: looks up a name on every site
  updater.py      checks GitHub Releases for a newer version (both apps)
  share.py        "Share with my phone": the comics folder as an OPDS library on your Wi-Fi
  rules.py        the site rules (rules/sites.json) and Check the sites
  android_bridge.py  runs the same engine in the Android app (its built-in browser instead of Chrome)
android/          the Android app (Kotlin screens; built by GitHub Actions)
assets/         icon
installer/      Inno Setup script that makes ComicScraper-Setup.exe
scripts/        build.bat (build the installer), run.bat (run from source)
.github/        automatic build on GitHub
```

## For developers

- Run from source: `pip install -r requirements.txt`, then `python app/gui.py` (or double-click `scripts/run.bat`)
- Build locally: double-click `scripts/build.bat`. It needs [Inno Setup 6](https://jrsoftware.org/isdl.php) for the installer.
- Release: push a tag such as `v1.0.1`. GitHub Actions builds the Windows installer and the Android APK
  and adds both to Releases. Run `git tag` first to see which numbers are taken.
- Android: built only by GitHub Actions (`android/`, Gradle + Chaquopy). Its signing key lives in four
  repository secrets (`ANDROID_KEYSTORE_B64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`,
  `ANDROID_KEY_PASSWORD`), never in the repo.
