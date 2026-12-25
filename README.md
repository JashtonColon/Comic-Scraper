# Longbox

Android comic and book reader. No ads, no account, no tracking.

- Reads CBZ, CBR (RAR4 and RAR5), CBT, ZIP, PDF and EPUB. Files are recognized by content, so a zip named `.cbr` opens. CB7 is not supported.
- Finds CBZ/CBR/CBT anywhere on the phone. PDF, EPUB and ZIP only in chosen folders and in `Comics`.
- Home shows the page you stopped on, next in series, unread and favorites. Ratings are 1 to 5 stars.
- Get comics: Digital Comic Museum, Comic Book Plus, two Internet Archive picks, any OPDS server.
- Android 7.0 or newer.

## Layout
- `src/.../Core.java`, `Book.java`: scanning, opening files, thumbnails. No Android code, so they run on a PC.
- `src/.../MainActivity.java`: Android side (permissions, storage, downloads, PDF drawing).
- `src/.../BrowseActivity.java`: the comic museum browser.
- `assets/`: screens and reader (`app.js`, `app.css`). `unrar-worker.js` is built from node-unrar-js (MIT) by `devtest/rar-worker.js`.
- `build.sh` makes the APK. Keep `longbox.keystore`: updates only install over the old app if signed with it.

## Testing on a PC
    python3 devtest/make_comics.py /tmp/lb/phone
    javac -d /tmp/lb/classes src/com/longbox/reader/{Core,Book}.java devtest/DevServer.java
    java -cp /tmp/lb/classes DevServer /tmp/lb/phone /tmp/lb/store assets 8124 &
    python3 devtest/test.py /tmp/lb 8124

## Later task: Google Drive progress sync
Not built yet. What is already in place:
- `state.json` holds `books[id] = {p, n, at, done, stars, up}`: page, page count, last read, finished, rating, last changed.
- `id` comes from file name + size, so the same file has the same id on every phone.
- `up` is stamped on every change.

Steps:
1. In Google Cloud Console, create a project, turn on the Drive API, and make an Android OAuth client for `com.longbox.reader` with the SHA-1 of `longbox.keystore`. Only the account owner can do this.
2. Sign in with the `drive.appdata` scope only: a hidden app folder, no access to other Drive files.
3. On open: download `state.json`, merge per book keeping the higher `up`, save. On close and after reading: upload.
4. Settings: Connect Google Drive, last synced time, Sync now, Disconnect.
