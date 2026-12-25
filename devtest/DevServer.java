import com.longbox.reader.*;
import com.sun.net.httpserver.*;
import java.awt.image.BufferedImage; import java.io.*; import java.net.*; import java.nio.file.*; import java.util.*; import java.util.concurrent.*; import javax.imageio.*;
/** Runs the app's real Core on a PC so the screens can be tested in a browser. Usage: DevServer <comics> <work> <assets> <port> */
public class DevServer implements Core.Platform {
  static Path assets, store;
  public InputStream asset(String n) throws IOException { return Files.newInputStream(assets.resolve(n)); }
  public byte[] shrink(byte[] b, int w) { try { BufferedImage i = ImageIO.read(new ByteArrayInputStream(b)); if (i == null) return null; w = Math.min(w, i.getWidth()); int h = i.getHeight() * w / i.getWidth();
    BufferedImage o = new BufferedImage(w, h, 1); var g = o.createGraphics(); g.setRenderingHint(java.awt.RenderingHints.KEY_INTERPOLATION, java.awt.RenderingHints.VALUE_INTERPOLATION_BICUBIC); g.drawImage(i, 0, 0, w, h, null); var out = new ByteArrayOutputStream(); ImageIO.write(o, "jpg", out); return out.toByteArray(); } catch (IOException e) { return null; } }
  static byte[] sh(String... c) throws Exception { Process p = new ProcessBuilder(c).redirectError(ProcessBuilder.Redirect.DISCARD).start(); return p.getInputStream().readAllBytes(); }
  public int pdfPages(File f) throws Exception { return Integer.parseInt(new String(sh("pdfinfo", f.getPath())).replaceAll("(?s).*Pages:\\s+(\\d+).*", "$1")); }
  public byte[] pdfPage(File f, int n, int w) throws Exception { return sh("pdftoppm", "-f", "" + (n + 1), "-l", "" + (n + 1), "-scale-to-x", "" + w, "-scale-to-y", "-1", "-jpeg", f.getPath()); }
  public byte[] net(String u) { return null; }
  public static void main(String[] a) throws Exception {
    File comics = new File(a[0]); store = Path.of(a[1]); assets = Path.of(a[2]); Files.createDirectories(store);
    Core core = new Core(new DevServer(), store.resolve("cache").toFile());
    HttpServer s = HttpServer.create(new InetSocketAddress("127.0.0.1", Integer.parseInt(a[3])), 0); s.setExecutor(Executors.newFixedThreadPool(8));
    s.createContext("/", x -> { String p = x.getRequestURI().getPath(); byte[] in = x.getRequestBody().readAllBytes(); Core.Response r;
      if (p.startsWith("/_/")) { String[] q = new String(in, "UTF-8").split("\u0001", -1); String o = "true"; try { switch (p.substring(3)) {
        case "load": Path f = store.resolve(q[0] + ".json"); o = Files.exists(f) ? Files.readString(f) : ""; break; case "save": Core.write(store.resolve(q[0] + ".json").toFile(), q[1].getBytes("UTF-8")); break;
        case "scan": List<File> l = new ArrayList<>(); l.add(new File(comics, "Comics")); for (String k : q[0].split("\n")) if (!k.isEmpty()) l.add(new File(k)); o = core.scan(q[1].equals("true") ? List.of(comics) : List.of(), l); break;
        case "vols": o = "[" + Core.q(comics.getPath()) + "]"; break; case "dirs": o = core.listDirs(q[0]); break; case "remove": o = "" + core.delete(q[0]); break;
        case "thumb": core.saveThumb(q[0], Base64.getDecoder().decode(q[1])); break; case "rb": core.rarBegin(q[0]); break; case "rp": core.rarPage(q[0], q[1], Base64.getDecoder().decode(q[2])); break; case "re": o = "" + core.rarEnd(q[0]); break; case "ra": core.rarAbort(); break; } } catch (Exception e) { e.printStackTrace(); o = "false"; }
        byte[] b = o.getBytes("UTF-8"); x.sendResponseHeaders(200, b.length == 0 ? -1 : b.length); x.getResponseBody().write(b); x.close(); return; }
      r = core.handle(p); byte[] b = r.body.readAllBytes(); x.getResponseHeaders().set("Content-Type", r.mime); if (r.untrusted) x.getResponseHeaders().set("Content-Security-Policy", "default-src 'self' data: 'unsafe-inline'; script-src 'none'; connect-src 'none'"); x.sendResponseHeaders(r.status, b.length == 0 ? -1 : b.length); x.getResponseBody().write(b); x.close(); });
    s.start(); System.out.println("ready");
  }
}
