package com.longbox.reader;

import java.io.*;
import java.nio.charset.Charset;
import java.util.*;
import java.util.zip.*;

/** One open file. The type comes from its contents: plenty of ".cbr" files are really zips. */
class Book {
    static final int UNKNOWN = 0, ZIP = 1, RAR = 2, PDF = 3, TAR = 4, EPUB = 5;

    final int kind;
    private final File file;
    private final Core.Platform platform;
    private ZipFile zip;
    private RandomAccessFile tar;
    private final List<String> names = new ArrayList<String>();
    private final Map<String, long[]> tarAt = new HashMap<String, long[]>();
    private int pdfCount;

    Book(File f, Core.Platform p) throws Exception {
        file = f; platform = p;
        int k = sniff(f);
        if (k == ZIP) {
            zip = openZip(f);
            if (zip.getEntry("META-INF/container.xml") != null) k = EPUB;
            Enumeration<? extends ZipEntry> en = zip.entries();
            while (en.hasMoreElements()) { ZipEntry e = en.nextElement(); if (!e.isDirectory() && isImage(e.getName())) names.add(e.getName()); }
        } else if (k == TAR) readTar();
        else if (k == PDF) pdfCount = p.pdfPages(f);
        else if (k == UNKNOWN) throw new IOException("Not a book");
        kind = k;
        Collections.sort(names, new Comparator<String>() {
            public int compare(String a, String b) { return Core.natural(a, b); }
        });
    }

    private static ZipFile openZip(File f) throws IOException {
        try { return new ZipFile(f); }
        catch (Exception e) {
            // File names saved in an old encoding
            try { return ZipFile.class.getConstructor(File.class, Charset.class).newInstance(f, Charset.forName("ISO-8859-1")); }
            catch (Exception e2) { throw new IOException("Damaged zip"); }
        }
    }

    static int sniff(File f) throws IOException {
        byte[] h = new byte[512];
        FileInputStream in = new FileInputStream(f);
        int n = 0;
        try { for (int r; n < 512 && (r = in.read(h, n, 512 - n)) > 0; ) n += r; } finally { in.close(); }
        if (n > 4 && h[0] == 'P' && h[1] == 'K') return ZIP;
        if (n > 6 && h[0] == 'R' && h[1] == 'a' && h[2] == 'r' && h[3] == '!') return RAR;
        String head = new String(h, 0, n, "ISO-8859-1");
        if (head.contains("%PDF-")) return PDF;
        if (n > 262 && head.startsWith("ustar", 257)) return TAR;
        return UNKNOWN;
    }

    static boolean isImage(String n) {
        String base = n.substring(n.lastIndexOf('/') + 1);
        if (base.startsWith(".") || n.startsWith("__MACOSX")) return false;
        return n.toLowerCase(Locale.ROOT).matches(".*\\.(jpe?g|png|webp|gif|avif|bmp)");
    }

    private void readTar() throws IOException {
        tar = new RandomAccessFile(file, "r");
        byte[] h = new byte[512];
        long pos = 0;
        String longName = null;
        while (pos + 512 <= tar.length()) {
            tar.seek(pos); tar.readFully(h);
            if (h[0] == 0) break;
            String name = cut(h, 0, 100), prefix = cut(h, 345, 155), sz = cut(h, 124, 12).trim();
            long size;
            try { size = sz.length() == 0 ? 0 : Long.parseLong(sz, 8); } catch (NumberFormatException e) { break; }
            if (size < 0) break;
            if (h[156] == 'L') { byte[] b = new byte[(int) Math.min(size, 4096)]; tar.readFully(b); longName = cut(b, 0, b.length); }
            else {
                String full = longName != null ? longName : prefix.length() > 0 && h[262] == 0 ? prefix + "/" + name : name;
                longName = null;
                if ((h[156] == '0' || h[156] == 0) && isImage(full)) { names.add(full); tarAt.put(full, new long[] { pos + 512, size }); }
            }
            pos += 512 + (size + 511) / 512 * 512;
        }
    }
    private static String cut(byte[] b, int at, int len) throws IOException {
        int e = at; while (e < at + len && b[e] != 0) e++;
        return new String(b, at, e - at, "UTF-8");
    }

    int count() { return kind == PDF ? pdfCount : names.size(); }
    String pageName(int n) { return kind == PDF ? "page.jpg" : names.get(n); }

    synchronized byte[] page(int n) throws Exception {
        if (kind == PDF) return platform.pdfPage(file, n, 1600);
        return entry(names.get(n));
    }

    synchronized byte[] entry(String name) throws IOException {
        if (tar != null) {
            long[] at = tarAt.get(name);
            if (at == null) return null;
            byte[] b = new byte[(int) at[1]];
            tar.seek(at[0]); tar.readFully(b);
            return b;
        }
        if (zip == null) return null;
        ZipEntry e = zip.getEntry(name);
        return e == null ? null : Core.readAll(zip.getInputStream(e));
    }

    byte[] cover() throws Exception {
        if (kind == PDF) return platform.pdfPage(file, 0, 420);
        if (names.isEmpty()) return null;
        String pick = names.get(0);
        if (kind == EPUB) for (String n : names) if (n.toLowerCase(Locale.ROOT).contains("cover")) { pick = n; break; }
        return entry(pick);
    }

    synchronized void close() {
        try { if (zip != null) zip.close(); if (tar != null) tar.close(); } catch (IOException e) { /* already closed */ }
    }
}
