package il.org.limood.tv;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.Uri;
import android.webkit.WebResourceResponse;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.HashMap;
import java.util.Map;

/**
 * The board's files are inside the app: the page, its scripts and the site's data (holidays, parashot,
 * the cities' zmanim). Requests the board makes to limood.org.il for these files are answered from here,
 * never from the internet, so the board works without internet from its very first start.
 *
 * Two copies: the one packed in the app (assets/site/, made by tools/bundle_site.py), and a newer one
 * downloaded from the site when there is internet (files/site/). The newer one wins.
 * The Google sheet, Hebcal and the like are still asked over the internet by the page, which keeps
 * their last answers on the device as before.
 */
final class LocalSite {
    static final String BASE = "https://" + MainActivity.SITE;
    static final String LIST = BASE + "/tv/app-files.json";
    private static final Object LOCK = new Object();

    private LocalSite() { }

    /** "/tv/" → "tv/index.html", "/shared.js" → "shared.js"; null when outside the site's files. */
    static String fileOf(String path) {
        if (path == null || path.isEmpty()) return null;
        if (path.contains("..")) return null;
        String rel = path.startsWith("/") ? path.substring(1) : path;
        if (rel.isEmpty() || rel.endsWith("/")) rel += "index.html";
        return rel;
    }

    private static File downloaded(Context c) { return new File(c.getFilesDir(), "site"); }

    /** The answer for a request to the site, or null to let it go to the internet as usual. */
    static WebResourceResponse answer(Context c, Uri u, String method) {
        if (u == null || !MainActivity.isOurs(u)) return null;
        if (method != null && !"GET".equalsIgnoreCase(method)) return null;
        String rel = fileOf(u.getPath());
        if (rel == null) return null;
        InputStream in = open(c, rel);
        if (in == null) return null;                          // not one of the board's files
        Map<String, String> h = new HashMap<>();
        h.put("Cache-Control", "no-store");
        h.put("Access-Control-Allow-Origin", "*");
        String mime = mime(rel);
        return new WebResourceResponse(mime, mime.startsWith("image/") || mime.startsWith("font/") ? null : "utf-8", 200, "OK", h, in);
    }

    private static InputStream open(Context c, String rel) {
        synchronized (LOCK) {
            File f = new File(downloaded(c), rel);
            try {
                if (f.isFile()) return new FileInputStream(f);
            } catch (IOException ignored) { }
            try {
                return c.getAssets().open("site/" + rel);
            } catch (IOException e) {
                return null;
            }
        }
    }

    static String mime(String rel) {
        if (rel.endsWith(".html")) return "text/html";
        if (rel.endsWith(".js")) return "application/javascript";
        if (rel.endsWith(".json")) return "application/json";
        if (rel.endsWith(".css")) return "text/css";
        if (rel.endsWith(".png")) return "image/png";
        if (rel.endsWith(".woff2")) return "font/woff2";
        if (rel.endsWith(".svg")) return "image/svg+xml";
        return "application/octet-stream";
    }

    /** The version the board's files are at now (the site's build time). */
    static String build(Context c) {
        SharedPreferences p = c.getSharedPreferences("app", Context.MODE_PRIVATE);
        String packed = packedBuild(c);
        String got = p.getString("siteBuild", null);
        if (got == null) return packed;
        if (newer(packed, got)) {     // a newer app version packs newer files than an old download: those win
            synchronized (LOCK) { delete(downloaded(c)); }
            p.edit().remove("siteBuild").apply();
            return packed;
        }
        return got;
    }

    /** Build times are seconds since 1970. */
    static boolean newer(String a, String b) {
        try { return Long.parseLong(a.trim()) > Long.parseLong(b.trim()); } catch (Exception e) { return false; }
    }

    private static String packedBuild(Context c) {
        try (InputStream in = c.getAssets().open("site/build.txt")) {
            return new String(read(in, 64), "UTF-8").trim();
        } catch (IOException e) {
            return "0";
        }
    }

    /**
     * Brings the site's newer files, when there are any (runs on a background thread).
     * All the files are fetched first and only then replace the old ones, so a cut connection
     * never leaves half a version. Returns true when a new version was put in place.
     */
    static boolean update(Context c) {
        try {
            JSONObject list = new JSONObject(new String(get(LIST + "?t=" + System.currentTimeMillis(), 256 * 1024), "UTF-8"));
            String build = list.getString("build");
            String now = build(c);
            if (!newer(build, now)) return false;
            JSONArray files = list.getJSONArray("files");
            File fresh = new File(c.getFilesDir(), "site-new");
            delete(fresh);
            for (int i = 0; i < files.length(); i++) {
                String path = files.getString(i);
                String rel = fileOf(path);
                if (rel == null || !path.startsWith("/")) continue;
                byte[] body = get(BASE + path + "?build=" + build, 16 * 1024 * 1024);
                if (body.length == 0) throw new IOException("empty " + path);
                File f = new File(fresh, rel);
                File dir = f.getParentFile();
                if (dir != null && !dir.isDirectory() && !dir.mkdirs()) throw new IOException("mkdir " + dir);
                try (OutputStream out = new FileOutputStream(f)) { out.write(body); }
            }
            synchronized (LOCK) {
                File cur = downloaded(c), old = new File(c.getFilesDir(), "site-old");
                delete(old);
                if (cur.exists() && !cur.renameTo(old)) throw new IOException("rename");
                if (!fresh.renameTo(cur)) { old.renameTo(cur); throw new IOException("rename"); }
                delete(old);
                c.getSharedPreferences("app", Context.MODE_PRIVATE).edit().putString("siteBuild", build).apply();
            }
            return true;
        } catch (Exception e) {
            return false;                                     // no internet, or the site is busy: next time
        }
    }

    private static byte[] get(String url, int max) throws IOException {
        HttpURLConnection h = (HttpURLConnection) new URL(url).openConnection();
        h.setConnectTimeout(15000);
        h.setReadTimeout(30000);
        h.setUseCaches(false);
        h.setRequestProperty("Cache-Control", "no-cache");
        try {
            if (h.getResponseCode() != 200) throw new IOException("HTTP " + h.getResponseCode() + " " + url);
            try (InputStream in = h.getInputStream()) { return read(in, max); }
        } finally {
            h.disconnect();
        }
    }

    private static byte[] read(InputStream in, int max) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[16384];
        int n;
        while ((n = in.read(buf)) > 0) {
            out.write(buf, 0, n);
            if (out.size() > max) throw new IOException("too big");
        }
        return out.toByteArray();
    }

    private static void delete(File f) {
        if (f == null || !f.exists()) return;
        File[] kids = f.listFiles();
        if (kids != null) for (File k : kids) delete(k);
        f.delete();
    }
}
