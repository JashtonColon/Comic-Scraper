package com.longbox.reader;

import java.io.*;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Everything that is not Android-specific: finding books, opening them and
 * answering the UI's requests. Kept free of android.* so it can be tested on a PC.
 */
public class Core {
    /** The few things that differ between the phone and the desktop test server. */
    public interface Platform {
        InputStream asset(String name) throws IOException;
        /** Scales an encoded image down to maxW and returns a JPEG, or null if it can't be decoded. */
        byte[] shrink(byte[] image, int maxW);
        int pdfPages(File f) throws Exception;
        byte[] pdfPage(File f, int page, int width) throws Exception;
        /** Loads a remote image, adding the sign-in for a matching saved library. */
        byte[] net(String url) throws Exception;
    }

    public static class Response {
        public int status = 200;
        public String mime = "application/octet-stream";
        public InputStream body;
        public long length = -1;
        public boolean cache;
        public boolean untrusted;
        static Response bytes(byte[] b, String mime, boolean cache) {
            Response r = new Response();
            r.body = new ByteArrayInputStream(b); r.length = b.length; r.mime = mime; r.cache = cache;
            return r;
        }
        static Response text(int status, String s, String mime) {
            byte[] b;
            try { b = s.getBytes("UTF-8"); } catch (UnsupportedEncodingException e) { b = new byte[0]; }
            Response r = bytes(b, mime, false); r.status = status; return r;
        }
    }

    static final Set<String> COMIC = new HashSet<String>(Arrays.asList("cbz", "cbr", "cbt"));
    static final Set<String> BOOK = new HashSet<String>(Arrays.asList("cbz", "cbr", "cbt", "zip", "rar", "tar", "pdf", "epub"));
    static final long RAR_CACHE_LIMIT = 1500L * 1024 * 1024;

    final Platform platform;
    final File cache;
    final Map<String, File> files = new ConcurrentHashMap<String, File>();
    private final Object[] thumbLocks = { new Object(), new Object(), new Object() };
    private final LinkedHashMap<String, Book> open = new LinkedHashMap<String, Book>(8, .75f, true);

    public Core(Platform p, File cacheDir) {
        platform = p; cache = cacheDir;
        new File(cache, "thumbs").mkdirs(); new File(cache, "peek").mkdirs(); new File(cache, "rar").mkdirs();
    }

    // ---- finding books -------------------------------------------------

    /** everywhere: volumes searched for comic files only. picked: folders where every book type counts. */
    public synchronized String scan(List<File> everywhere, List<File> picked) {
        Map<String, File> found = new HashMap<String, File>();
        StringBuilder out = new StringBuilder("[");
        Set<String> seen = new HashSet<String>();
        for (File f : picked) walk(f, BOOK, 0, seen, found, out);
        for (File f : everywhere) walk(f, COMIC, 0, seen, found, out);
        files.keySet().retainAll(found.keySet());
        files.putAll(found);
        return out.append("]").toString();
    }

    private void walk(File dir, Set<String> exts, int depth, Set<String> seen, Map<String, File> found, StringBuilder out) {
        if (depth > 12) return;
        File[] kids = dir.listFiles();
        if (kids == null) return;
        for (File f : kids) {
            String name = f.getName();
            if (name.startsWith(".")) continue;
            int dot = name.lastIndexOf('.');
            String ext = dot < 0 ? "" : name.substring(dot + 1).toLowerCase(Locale.ROOT);
            if (exts.contains(ext) && f.isFile()) {
                if (!seen.add(f.getAbsolutePath())) continue;
                long size = f.length();
                if (size == 0) continue;
                String id = id(name, size);
                if (found.containsKey(id)) continue;
                found.put(id, f);
                if (out.length() > 1) out.append(',');
                out.append("{\"id\":").append(q(id)).append(",\"name\":").append(q(name.substring(0, dot)))
                   .append(",\"ext\":").append(q(ext)).append(",\"dir\":").append(q(f.getParent()))
                   .append(",\"size\":").append(size).append(",\"added\":").append(f.lastModified()).append('}');
            } else if (f.isDirectory()) {
                if (depth == 0 && name.equals("Android")) continue;
                walk(f, exts, depth + 1, seen, found, out);
            }
        }
    }

    /** Same file name + size gives the same id on any phone, so progress can be matched up when syncing. */
    static String id(String name, long size) {
        try {
            byte[] h = MessageDigest.getInstance("SHA-1").digest((name + "|" + size).getBytes("UTF-8"));
            StringBuilder s = new StringBuilder();
            for (int i = 0; i < 8; i++) s.append(String.format("%02x", h[i] & 255));
            return s.toString();
        } catch (Exception e) { throw new RuntimeException(e); }
    }

    /** Folder chooser: sub-folders of a path with how many books sit directly inside. */
    public String listDirs(String path) {
        File[] kids = new File(path).listFiles();
        if (kids == null) return "[]";
        Arrays.sort(kids, new Comparator<File>() {
            public int compare(File a, File b) { return natural(a.getName(), b.getName()); }
        });
        StringBuilder out = new StringBuilder("[");
        for (File f : kids) {
            if (!f.isDirectory() || f.getName().startsWith(".")) continue;
            String[] inside = f.list();
            int n = 0;
            if (inside != null) for (String s : inside) {
                int d = s.lastIndexOf('.');
                if (d > 0 && BOOK.contains(s.substring(d + 1).toLowerCase(Locale.ROOT))) n++;
            }
            if (out.length() > 1) out.append(',');
            out.append("{\"name\":").append(q(f.getName())).append(",\"path\":").append(q(f.getAbsolutePath()))
               .append(",\"books\":").append(n).append('}');
        }
        return out.append("]").toString();
    }

    public boolean delete(String id) {
        File f = files.get(id);
        if (f == null) return false;
        synchronized (open) { Book b = open.remove(id); if (b != null) b.close(); }
        if (!f.delete()) return false;
        files.remove(id);
        new File(cache, "rar/" + id + ".cbz").delete();
        new File(cache, "thumbs/" + id + ".jpg").delete();
        return true;
    }

    // ---- answering the UI ----------------------------------------------

    public Response handle(String path) {
        try {
            if (path.equals("/")) path = "/index.html";
            String[] p = path.split("/", 5);
            String kind = p[1];
            if (kind.equals("thumb")) return image(thumb(p[2]));
            if (kind.equals("peek")) return image(peek(p[2], Integer.parseInt(p[3])));
            if (kind.equals("pages")) return Response.text(200, pages(p[2]), "application/json");
            if (kind.equals("page")) {
                Book b = book(p[2]);
                int n = Integer.parseInt(p[3]);
                return Response.bytes(b.page(n), mime(b.pageName(n)), true);
            }
            if (kind.equals("epub")) {
                String inner = path.substring(("/epub/" + p[2] + "/").length());
                byte[] b = book(p[2]).entry(inner);
                if (b == null) return missing();
                Response r = Response.bytes(b, mime(inner), false);
                r.untrusted = true;
                return r;
            }
            if (kind.equals("raw")) {
                File f = files.get(p[2]);
                if (f == null) return missing();
                Response r = new Response();
                r.body = new BufferedInputStream(new FileInputStream(f), 1 << 16); r.length = f.length();
                return r;
            }
            if (kind.equals("net")) {
                String hex = p[2];
                byte[] raw = new byte[hex.length() / 2];
                for (int i = 0; i < raw.length; i++) raw[i] = (byte) Integer.parseInt(hex.substring(i * 2, i * 2 + 2), 16);
                return image(platform.net(new String(raw, "UTF-8")));
            }
            if (path.contains("..")) return missing();
            InputStream in = platform.asset(path.substring(1));
            if (in == null) return missing();
            return Response.bytes(readAll(in), mime(path), false);
        } catch (Throwable t) {
            return Response.text(404, String.valueOf(t.getMessage()), "text/plain");
        }
    }

    private static Response missing() { return Response.text(404, "Not found", "text/plain"); }
    private static Response image(byte[] b) { return b == null ? missing() : Response.bytes(b, "image/jpeg", true); }

    private String pages(String id) {
        File f = files.get(id);
        if (f == null) return "{\"kind\":\"error\",\"why\":\"This file has been moved or deleted.\"}";
        try {
            Book b = book(id);
            if (b.kind == Book.RAR) return "{\"kind\":\"rar\"}";
            if (b.kind == Book.EPUB) return "{\"kind\":\"epub\"}";
            if (b.count() == 0) return "{\"kind\":\"error\",\"why\":\"There are no pictures inside this file.\"}";
            return "{\"kind\":\"images\",\"n\":" + b.count() + "}";
        } catch (Throwable t) {
            return "{\"kind\":\"error\",\"why\":\"This file is damaged or isn't really a book.\"}";
        }
    }

    Book book(String id) throws Exception {
        synchronized (open) {
            Book b = open.get(id);
            if (b != null && !(b.kind == Book.RAR && rarFile(id).exists())) return b;
            File f = files.get(id);
            if (f == null) throw new FileNotFoundException("File is gone");
            File unpacked = rarFile(id);
            if (unpacked.exists()) { f = unpacked; f.setLastModified(System.currentTimeMillis()); }
            b = new Book(f, platform);
            open.put(id, b);
            if (open.size() > 4) {
                Iterator<Book> it = open.values().iterator();
                Book old = it.next(); it.remove(); old.close();
            }
            return b;
        }
    }

    private byte[] thumb(String id) throws Exception {
        File out = new File(cache, "thumbs/" + id + ".jpg");
        if (out.exists()) return readAll(new FileInputStream(out));
        synchronized (thumbLocks[(id.hashCode() & 0x7fffffff) % thumbLocks.length]) {
            if (out.exists()) return readAll(new FileInputStream(out));
            File f = files.get(id);
            if (f == null) return null;
            // A private Book, so scrolling covers never evicts the one being read.
            File un = rarFile(id);
            Book b = new Book(un.exists() ? un : f, platform);
            try {
                byte[] img = b.cover();
                if (img == null) return null;
                byte[] small = platform.shrink(img, 420);
                if (small != null) write(out, small);
                return small;
            } finally { b.close(); }
        }
    }

    public void saveThumb(String id, byte[] img) throws IOException {
        byte[] small = platform.shrink(img, 420);
        if (small != null && files.containsKey(id)) write(new File(cache, "thumbs/" + id + ".jpg"), small);
    }

    /** The page you stopped on, for the home screen. */
    private byte[] peek(String id, int n) throws Exception {
        File out = new File(cache, "peek/" + id + "-" + n + ".jpg");
        if (out.exists()) return readAll(new FileInputStream(out));
        Book b = book(id);
        if (b.kind == Book.RAR || b.kind == Book.EPUB) return null;
        byte[] small = platform.shrink(b.page(n), 1000);
        if (small != null) {
            File[] old = new File(cache, "peek").listFiles();
            if (old != null) for (File o : old) if (o.getName().startsWith(id) || old.length > 60) o.delete();
            write(out, small);
        }
        return small;
    }

    // ---- RAR: unpacked by the UI, stored here as a plain zip -------------

    private File rarFile(String id) { return new File(cache, "rar/" + id + ".cbz"); }
    private java.util.zip.ZipOutputStream rarOut; private File rarTmp; private String rarId;

    public synchronized void rarBegin(String id) throws IOException {
        rarAbort();
        rarId = id; rarTmp = new File(cache, "rar/" + id + ".part");
        rarOut = new java.util.zip.ZipOutputStream(new BufferedOutputStream(new FileOutputStream(rarTmp), 1 << 16));
        rarOut.setLevel(0);
    }
    public synchronized void rarPage(String id, String name, byte[] data) throws IOException {
        if (rarOut == null || !id.equals(rarId)) throw new IOException("Not unpacking this file");
        rarOut.putNextEntry(new java.util.zip.ZipEntry(name)); rarOut.write(data); rarOut.closeEntry();
    }
    public synchronized boolean rarEnd(String id) throws IOException {
        if (rarOut == null || !id.equals(rarId)) return false;
        rarOut.close(); rarOut = null;
        boolean ok = rarTmp.renameTo(rarFile(id));
        File[] all = new File(cache, "rar").listFiles();
        if (all != null) {
            Arrays.sort(all, new Comparator<File>() {
                public int compare(File a, File b) { return Long.compare(b.lastModified(), a.lastModified()); }
            });
            long total = 0;
            for (File f : all) { total += f.length(); if (total > RAR_CACHE_LIMIT && !f.equals(rarFile(id))) f.delete(); }
        }
        return ok;
    }
    public synchronized void rarAbort() {
        if (rarOut != null) try { rarOut.close(); } catch (IOException e) { /* being thrown away */ }
        rarOut = null;
        if (rarTmp != null) rarTmp.delete();
    }

    // ---- downloads -------------------------------------------------------

    public static String safeName(String n) {
        n = n.replaceAll("[\\\\/:*?\"<>|\\p{Cntrl}]", " ").replaceAll("\\s+", " ").trim();
        while (n.startsWith(".")) n = n.substring(1);
        if (n.length() > 120) {
            int d = n.lastIndexOf('.');
            String ext = d > 0 && n.length() - d < 6 ? n.substring(d) : "";
            n = n.substring(0, 120 - ext.length()).trim() + ext;
        }
        return n.length() == 0 ? "comic" : n;
    }

    /** Works out what a finished download really is, from its contents. Null means it isn't a book. */
    public static String realExt(File f, String name) throws IOException {
        int k = Book.sniff(f);
        String n = name.toLowerCase(Locale.ROOT);
        if (k == Book.ZIP) return n.endsWith(".epub") ? "epub" : "cbz";
        if (k == Book.EPUB) return "epub";
        if (k == Book.RAR) return "cbr";
        if (k == Book.PDF) return "pdf";
        if (k == Book.TAR) return "cbt";
        return null;
    }

    public static File place(File part, File dir, String name) throws IOException {
        String ext = realExt(part, name);
        if (ext == null) { part.delete(); throw new IOException("That link gave a web page, not a comic. You may need to sign in on the site first."); }
        int d = name.lastIndexOf('.');
        String base = d > 0 && name.length() - d <= 5 ? name.substring(0, d) : name;
        File out = new File(dir, base + "." + ext);
        for (int i = 2; out.exists(); i++) {
            if (out.length() == part.length()) { part.delete(); return out; }
            out = new File(dir, base + " (" + i + ")." + ext);
        }
        if (!part.renameTo(out)) throw new IOException("Couldn't save the file.");
        return out;
    }

    // ---- helpers -----------------------------------------------------------

    public static void write(File f, byte[] b) throws IOException {
        File t = new File(f.getPath() + "." + Thread.currentThread().getId() + ".tmp");
        FileOutputStream o = new FileOutputStream(t);
        try { o.write(b); o.getFD().sync(); } finally { o.close(); }
        if (!t.renameTo(f)) { t.delete(); throw new IOException("Couldn't save"); }
    }

    public static byte[] readAll(InputStream in) throws IOException {
        try {
            ByteArrayOutputStream o = new ByteArrayOutputStream(1 << 16);
            byte[] buf = new byte[1 << 16];
            for (int n; (n = in.read(buf)) > 0; ) o.write(buf, 0, n);
            return o.toByteArray();
        } finally { in.close(); }
    }

    public static String q(String s) {
        StringBuilder b = new StringBuilder("\"");
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (c == '"' || c == '\\') b.append('\\').append(c);
            else if (c < 32 || c == 0x2028 || c == 0x2029 || c == '<') b.append(String.format("\\u%04x", (int) c));
            else b.append(c);
        }
        return b.append('"').toString();
    }

    /** "Page 2" before "Page 10". */
    public static int natural(String a, String b) {
        int i = 0, j = 0;
        while (i < a.length() && j < b.length()) {
            char x = a.charAt(i), y = b.charAt(j);
            if (Character.isDigit(x) && Character.isDigit(y)) {
                int si = i, sj = j;
                while (i < a.length() && Character.isDigit(a.charAt(i))) i++;
                while (j < b.length() && Character.isDigit(b.charAt(j))) j++;
                String m = a.substring(si, i).replaceFirst("^0+(?=.)", ""), n = b.substring(sj, j).replaceFirst("^0+(?=.)", "");
                int c = m.length() != n.length() ? m.length() - n.length() : m.compareTo(n);
                if (c != 0) return c;
            } else {
                int c = Character.toLowerCase(x) - Character.toLowerCase(y);
                if (c != 0) return c;
                i++; j++;
            }
        }
        int c = (a.length() - i) - (b.length() - j);
        return c != 0 ? c : a.compareTo(b);
    }

    static String mime(String n) {
        n = n.toLowerCase(Locale.ROOT);
        String e = n.substring(n.lastIndexOf('.') + 1);
        if (e.equals("jpg") || e.equals("jpeg")) return "image/jpeg";
        if (e.equals("png") || e.equals("gif") || e.equals("webp") || e.equals("avif") || e.equals("bmp")) return "image/" + e;
        if (e.equals("svg")) return "image/svg+xml";
        if (e.equals("html") || e.equals("htm")) return "text/html";
        if (e.equals("xhtml")) return "application/xhtml+xml";
        if (e.equals("xml") || e.equals("opf") || e.equals("ncx")) return "application/xml";
        if (e.equals("js")) return "text/javascript";
        if (e.equals("css")) return "text/css";
        if (e.equals("woff2") || e.equals("woff") || e.equals("ttf") || e.equals("otf")) return "font/" + e;
        if (e.equals("wasm")) return "application/wasm";
        return "application/octet-stream";
    }
}
