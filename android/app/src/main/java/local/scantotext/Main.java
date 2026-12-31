package local.scantotext;

import android.app.Activity;
import android.content.ClipData;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.*;

import java.io.*;
import java.util.*;
import java.util.concurrent.*;

/** The window: one local page. All reading is done by the same Python code as on the desktop. */
public class Main extends Activity {
    private static volatile android.content.Context appContext;

    /** Thermal pressure and battery temperature in tenths of a degree Celsius. */
    public static int[] heatReadings() {
        int state = -1, battery = -1;
        android.content.Context c = appContext;
        if (c == null) return new int[]{state, battery};
        if (Build.VERSION.SDK_INT >= 29) {
            state = -2; // Supported API unavailable: do not treat this as a cool device.
            try {
                android.os.PowerManager pm = c.getSystemService(android.os.PowerManager.class);
                if (pm != null) state = pm.getCurrentThermalStatus();
            } catch (RuntimeException ignored) {}
        }
        try {
            Intent i = c.registerReceiver(null, new android.content.IntentFilter(Intent.ACTION_BATTERY_CHANGED));
            if (i != null) battery = i.getIntExtra(android.os.BatteryManager.EXTRA_TEMPERATURE, -1);
        } catch (RuntimeException ignored) {}
        return new int[]{state, battery};
    }
    static final int SCAN = 1, TEXT = 2, MODEL = 3, SAVE = 4, PHOTO = 5, ADD = 6;
    static PyObject py; // stays alive when the window is rebuilt
    static final ExecutorService pool = Executors.newCachedThreadPool();
    WebView web;
    String saveExt = ".pdf";
    Intent waiting;
    boolean loaded;
    String shot;

    @Override
    public void onCreate(Bundle b) {
        super.onCreate(b);
        appContext = getApplicationContext();
        web = new WebView(this);
        setContentView(web);
        if (Build.VERSION.SDK_INT >= 30)
            web.setOnApplyWindowInsetsListener(
                    (v, i) -> {
                        android.graphics.Insets s =
                                i.getInsets(
                                        WindowInsets.Type.systemBars()
                                                | WindowInsets.Type.displayCutout()
                                                | WindowInsets.Type.ime());
                        v.setPadding(0, 0, 0, 0);
                        float d = getResources().getDisplayMetrics().density;
                        js("inset(" + s.top / d + "," + s.bottom / d + ")");
                        return i;
                    });
        boolean dark =
                (getResources().getConfiguration().uiMode
                                & android.content.res.Configuration.UI_MODE_NIGHT_MASK)
                        == android.content.res.Configuration.UI_MODE_NIGHT_YES;
        bars(dark);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        web.getSettings().setBlockNetworkLoads(true);
        web.addJavascriptInterface(new Bridge(), "host");
        web.setWebViewClient(
                new WebViewClient() {
                    @Override
                    public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                        return true;
                    }
                });
        if (b == null) waiting = getIntent();
        else shot = b.getString("shot");
        web.loadDataWithBaseURL(
                "https://app.invalid/", read("app.html"), "text/html", "utf-8", null);
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission("android.permission.POST_NOTIFICATIONS")
                        != PackageManager.PERMISSION_GRANTED)
            requestPermissions(new String[] {"android.permission.POST_NOTIFICATIONS"}, 9);
    }

    /** dark clock and battery signs on the light page, and the other way round */
    void bars(boolean dark) {
        if (Build.VERSION.SDK_INT >= 30) {
            int m =
                    WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                            | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
            getWindow()
                    .getDecorView()
                    .getWindowInsetsController()
                    .setSystemBarsAppearance(dark ? 0 : m, m);
        } else
            getWindow()
                    .getDecorView()
                    .setSystemUiVisibility(
                            dark
                                    ? 0
                                    : View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR
                                            | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        int c = dark ? 0xff1d1d20 : 0xfffafafb;
        getWindow().setStatusBarColor(c);
        getWindow().setNavigationBarColor(c);
    }

    @Override
    public void onConfigurationChanged(android.content.res.Configuration c) {
        super.onConfigurationChanged(c);
        bars(
                (c.uiMode & android.content.res.Configuration.UI_MODE_NIGHT_MASK)
                        == android.content.res.Configuration.UI_MODE_NIGHT_YES);
    }

    @Override
    protected void onSaveInstanceState(Bundle b) {
        super.onSaveInstanceState(b);
        b.putString("shot", shot);
    } // the camera may push this app out of memory

    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        waiting = i;
        if (loaded) incoming();
    }

    @Override
    protected void onDestroy() {
        web.destroy();
        super.onDestroy();
    }

    @Override
    public void onBackPressed() {
        web.evaluateJavascript(
                "back()",
                r -> {
                    if (!"true".equals(r)) moveTaskToBack(true);
                });
    }

    String read(String n) {
        try (InputStream i = getAssets().open(n)) {
            ByteArrayOutputStream o = new ByteArrayOutputStream();
            copy(i, o, null, 0);
            return o.toString("UTF-8");
        } catch (IOException e) {
            return e.toString();
        }
    }

    void js(String s) {
        runOnUiThread(
                () -> {
                    if (!isDestroyed()) web.evaluateJavascript(s, null);
                });
    }

    void copy(InputStream i, OutputStream o, String what, long size) throws IOException {
        byte[] b = new byte[1 << 20];
        int n;
        long all = 0, last = 0;
        while ((n = i.read(b)) > 0) {
            o.write(b, 0, n);
            all += n;
            if (what != null && all - last > 40_000_000) {
                last = all;
                js("copying(" + JSONObject.quote(what) + "," + all + "," + size + ")");
            }
        }
    }

    /**
     * starts Python once; the reading engine and its language data are unpacked on the first run
     */
    synchronized PyObject python() throws Exception {
        if (py != null) return py;
        File td = new File(getFilesDir(), "tessdata"),
                ok =
                        new File(
                                td,
                                "ready-"
                                        + getPackageManager()
                                                .getPackageInfo(getPackageName(), 0)
                                                .versionName);
        td.mkdirs();
        if (!ok.exists()) {
            for (String n : getAssets().list("tessdata"))
                try (InputStream i = getAssets().open("tessdata/" + n);
                        OutputStream o = new FileOutputStream(new File(td, n))) {
                    copy(i, o, null, 0);
                }
            ok.createNewFile();
        }
        String lib = getApplicationInfo().nativeLibraryDir;
        if (!Python.isStarted()) Python.start(new AndroidPlatform(getApplicationContext()));
        PyObject env = Python.getInstance().getModule("os").get("environ");
        String[][] E = {
            {"SCANTOTEXT_THREADS", "1"},
            {"SCANTOTEXT_ANDROID", "1"},
            {"SCANTOTEXT_RESUME", new File(getNoBackupFilesDir(), "resume").getPath()},
            {"SCANTOTEXT_HARFBUZZ", lib + "/libstthb.so"},
            {"SCANTOTEXT_TESSERACT", lib + "/libtesseractcli.so"},
            {"TESSDATA_PREFIX", td.getPath()},
            {"SCANTOTEXT_LLAMA", lib + "/libllamaserver.so"},
            {"SCANTOTEXT_MODEL", new File(getFilesDir(), "model").getPath()},
            {"SCANTOTEXT_PHOTOS", Photos.dir(this).getPath()},
            {"TMPDIR", getCacheDir().getPath()}
        };
        for (String[] e : E) env.callAttr("__setitem__", e[0], e[1]);
        return py = Python.getInstance().getModule("scantotext.mobile");
    }

    String call(String name, String arg) {
        try {
            return python().callAttr("call", name, arg).toString();
        } catch (Throwable e) {
            try {
                return new JSONObject().put("error", String.valueOf(e.getMessage())).toString();
            } catch (JSONException x) {
                return "{\"error\":\"\"}";
            }
        }
    }

    class Bridge {
        /** answers come back through answer(id, json) */
        @JavascriptInterface
        public void call(int id, String name, String arg) {
            pool.execute(
                    () -> {
                        String r = Main.this.call(name, arg);
                        js(
                                "answer("
                                        + id
                                        + ","
                                        + r.replace("\u2028", " ").replace("\u2029", " ")
                                        + ")");
                    });
        }

        @JavascriptInterface
        public void ready() {
            runOnUiThread(
                    () -> {
                        loaded = true;
                        web.requestApplyInsets();
                        incoming();
                    });
        }

        @JavascriptInterface
        public void pick(int what) {
            runOnUiThread(
                    () -> {
                        Intent i =
                                new Intent(Intent.ACTION_OPEN_DOCUMENT)
                                        .addCategory(Intent.CATEGORY_OPENABLE);
                        if (what == ADD)
                            i.setType("image/*").putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                        else if (what == SCAN)
                            i.setType("*/*")
                                    .putExtra(
                                            Intent.EXTRA_MIME_TYPES,
                                            new String[] {"application/pdf", "image/*"})
                                    .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                        else if (what == TEXT) i.setType("text/*");
                        else i.setType("*/*").putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                        go(i, what);
                    });
        }

        @JavascriptInterface
        public void shoot() {
            runOnUiThread(Main.this::shoot);
        }

        @JavascriptInterface
        public void save(String ext, String name) {
            runOnUiThread(
                    () -> {
                        saveExt = ext;
                        go(
                                new Intent(Intent.ACTION_CREATE_DOCUMENT)
                                        .addCategory(Intent.CATEGORY_OPENABLE)
                                        .setType(
                                                ext.equals(".md") ? "text/markdown" :
                                                ext.equals(".zip") ? "application/zip" :
                                                !ext.equals(".odt")
                                                        ? "application/pdf"
                                                        : "application/vnd.oasis.opendocument.text")
                                        .putExtra(Intent.EXTRA_TITLE, ext.equals(".clean") ? name + " clean.pdf" : name + " text" + ext),
                                SAVE);
                    });
        }

        /** opens a page of the model, or Perplexity, in the web browser */
        @JavascriptInterface
        public void browse(String url) {
            if (!url.startsWith("https://huggingface.co/")
                    && !url.startsWith("https://github.com/LivingToast1/scan-to-text/issues/new?")
                    && !url.equals("https://www.perplexity.ai/computer")) return;
            runOnUiThread(
                    () -> {
                        try {
                            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
                        } catch (android.content.ActivityNotFoundException e) {
                            fail("No web browser was found. The address is: " + url);
                        }
                    });
        }

        @JavascriptInterface
        public void copy(String text) {
            runOnUiThread(() -> clip(text));
        }

        /** whether the explanation before a check by Perplexity was switched off */
        @JavascriptInterface
        public boolean quiet() {
            return getPreferences(MODE_PRIVATE).getBoolean("perplexity", false);
        }

        @JavascriptInterface
        public void beQuiet(boolean on) {
            getPreferences(MODE_PRIVATE).edit().putBoolean("perplexity", on).apply();
        }

        /** scan and text go to the Perplexity app; without it, into a .zip for its web page */
        @JavascriptInterface
        public void perplexity(String name, String prompt) {
            runOnUiThread(
                    () -> {
                        clip(prompt);
                        if (!hand(null, null)) {
                            saveExt = ".handover";
                            go(
                                    new Intent(Intent.ACTION_CREATE_DOCUMENT)
                                            .addCategory(Intent.CATEGORY_OPENABLE)
                                            .setType("application/zip")
                                            .putExtra(
                                                    Intent.EXTRA_TITLE,
                                                    name + " for Perplexity.zip"),
                                    SAVE);
                            return;
                        }
                        js("copying('the files for Perplexity',0,0)");
                        pool.execute(
                                () -> {
                                    try {
                                        ArrayList<Uri> U = new ArrayList<>();
                                        for (File f : handover(!several())) U.add(Photos.uri(f));
                                        runOnUiThread(
                                                () -> {
                                                    js("$('msg').hidden=true");
                                                    if (!hand(U, prompt))
                                                        fail("The Perplexity app did not open.");
                                                });
                                    } catch (Throwable e) {
                                        fail(e.getMessage() == null ? e.toString() : e.getMessage());
                                    }
                                });
                    });
        }

        /** true until the model page has been closed once */
        @JavascriptInterface
        public boolean first() {
            return !getPreferences(MODE_PRIVATE).getBoolean("setup", false);
        }

        @JavascriptInterface
        public void seen() {
            getPreferences(MODE_PRIVATE).edit().putBoolean("setup", true).apply();
        }

        /** keeps the work going while the window is in the background */
        @JavascriptInterface
        public void working(boolean on, String text) {
            runOnUiThread(
                    () -> {
                        Intent i = new Intent(Main.this, Work.class).putExtra("text", text);
                        try {
                            if (on) startForegroundService(i);
                            else stopService(i);
                        } catch (RuntimeException e) {
                            /* the work goes on while the window is open */
                        }
                    });
        }

        @JavascriptInterface
        public void finished(String title, String text) {
            if (!hasWindowFocus()) Work.tell(Main.this, title, text);
        }
    }

    static final String PPLX = "ai.perplexity.app.android";

    void clip(String text) {
        ((android.content.ClipboardManager) getSystemService(CLIPBOARD_SERVICE))
                .setPrimaryClip(ClipData.newPlainText("Scan to Text", text));
    }

    /** whether the Perplexity app takes more than one file at a time */
    boolean several() {
        return new Intent(Intent.ACTION_SEND_MULTIPLE)
                        .setPackage(PPLX)
                        .setType("*/*")
                        .resolveActivity(getPackageManager())
                != null;
    }

    /** gives files to the Perplexity app; without files, only tells whether it is there */
    boolean hand(ArrayList<Uri> U, String prompt) {
        boolean many = several();
        Intent i =
                new Intent(many ? Intent.ACTION_SEND_MULTIPLE : Intent.ACTION_SEND)
                        .setPackage(PPLX)
                        .setType(many ? "*/*" : "application/zip");
        if (i.resolveActivity(getPackageManager()) == null) return false;
        if (U == null) return true;
        if (many) i.putParcelableArrayListExtra(Intent.EXTRA_STREAM, U);
        else i.putExtra(Intent.EXTRA_STREAM, U.get(0));
        ClipData c = ClipData.newRawUri("", U.get(0));
        for (int k = 1; k < U.size(); k++) c.addItem(new ClipData.Item(U.get(k)));
        i.setClipData(c);
        i.putExtra(Intent.EXTRA_TEXT, prompt);
        i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        for (Uri u : U) grantUriPermission(PPLX, u, Intent.FLAG_GRANT_READ_URI_PERMISSION);
        try {
            startActivity(i);
            return true;
        } catch (android.content.ActivityNotFoundException | SecurityException e) {
            return false;
        }
    }

    /** writes the files for Perplexity into the cache; the previous ones are removed */
    List<File> handover(boolean zip) throws Exception {
        JSONObject j =
                new JSONObject(
                        call(
                                "perplexity",
                                new JSONObject()
                                        .put("dir", Photos.out(this).getPath())
                                        .put("zip", zip)
                                        .toString()));
        if (j.has("error")) throw new IOException(j.getString("error"));
        List<File> F = new ArrayList<>();
        JSONArray a = j.getJSONArray("ok");
        for (int k = 0; k < a.length(); k++) F.add(new File(a.getString(k)));
        return F;
    }

    void go(Intent i, int what) {
        try {
            startActivityForResult(i, what);
        } catch (android.content.ActivityNotFoundException e) {
            fail("No file manager was found on this device.");
        }
    }

    /**
     * one photograph by the phone's own camera app; it opens again after each one until the user
     * goes back
     */
    void shoot() {
        if (getFilesDir().getUsableSpace() < 300_000_000L) {
            fail("There is not enough free space on this device for more photographs.");
            return;
        }
        shot = "photo_" + System.currentTimeMillis() + ".jpg";
        Uri u = Photos.uri(shot);
        Intent i =
                new Intent(android.provider.MediaStore.ACTION_IMAGE_CAPTURE)
                        .putExtra(android.provider.MediaStore.EXTRA_OUTPUT, u)
                        .addFlags(
                                Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                                        | Intent.FLAG_GRANT_READ_URI_PERMISSION);
        i.setClipData(ClipData.newRawUri("", u));
        try {
            startActivityForResult(i, PHOTO);
        } catch (android.content.ActivityNotFoundException | SecurityException e) {
            fail("No camera app could be opened on this device.");
        }
    }

    void shotDone(int res) {
        if (shot == null) return;
        File f = new File(Photos.dir(this), shot);
        String n = shot;
        shot = null;
        if (res != RESULT_OK || f.length() == 0) {
            f.delete();
            js("shotsNew()");
            return;
        }
        pool.execute(
                () -> {
                    try {
                        call(
                                "photoadd",
                                new JSONObject()
                                        .put(
                                                "files",
                                                new JSONArray().put(new JSONArray().put(n).put(n)))
                                        .toString());
                    } catch (JSONException e) {
                        /* cannot happen */
                    }
                    js("shotsNew()");
                });
        shoot();
    }

    /** pictures in a form that Android knows and the reader does not become JPEG */
    static String readable(File f) throws IOException {
        String n = f.getName().toLowerCase(Locale.ROOT);
        if (!n.matches(".*\\.(heic|heif|avif|gif|dng)$") || Build.VERSION.SDK_INT < 28)
            return f.getName();
        android.graphics.Bitmap b =
                android.graphics.ImageDecoder.decodeBitmap(
                        android.graphics.ImageDecoder.createSource(f),
                        (d, i, s) ->
                                d.setAllocator(android.graphics.ImageDecoder.ALLOCATOR_SOFTWARE));
        File g = new File(f.getParentFile(), f.getName().replaceAll("\\.[^.]*$", ".jpg"));
        try (OutputStream o = new FileOutputStream(g)) {
            b.compress(android.graphics.Bitmap.CompressFormat.JPEG, 95, o);
        }
        b.recycle();
        f.delete();
        return g.getName();
    }

    /** any number of pictures is added to the list of photographs */
    void add(List<Uri> U) {
        pool.execute(
                () -> {
                    JSONArray A = new JSONArray();
                    String bad = null;
                    long t = System.currentTimeMillis();
                    int k = 0;
                    for (Uri u : U) {
                        String[] a = about(u);
                        js(
                                "copying("
                                        + JSONObject.quote("picture " + ++k + " of " + U.size())
                                        + ",0,0)");
                        String e =
                                a[0].contains(".")
                                        ? a[0].substring(a[0].lastIndexOf('.'))
                                                .toLowerCase(Locale.ROOT)
                                        : ".jpg";
                        File f = new File(Photos.dir(this), "photo_" + t + "_" + k + e);
                        try {
                            if (Long.parseLong(a[1])
                                    > f.getParentFile().getUsableSpace() - 200_000_000L)
                                throw new IOException(
                                        "There is not enough free space on this device.");
                            try (InputStream i = getContentResolver().openInputStream(u);
                                    OutputStream o = new FileOutputStream(f)) {
                                copy(i, o, null, 0);
                            }
                            A.put(new JSONArray().put(readable(f)).put(a[0]));
                        } catch (Exception x) {
                            f.delete();
                            bad =
                                    a[0]
                                            + ": "
                                            + (x.getMessage() == null
                                                    ? x.toString()
                                                    : x.getMessage());
                        }
                    }
                    String r;
                    try {
                        JSONObject j =
                                new JSONObject(
                                        call(
                                                "photoadd",
                                                new JSONObject().put("files", A).toString()));
                        r = j.optString("error", "");
                        if (r.isEmpty())
                            r = bad == null ? "" : "Not every picture could be added. " + bad;
                    } catch (JSONException x) {
                        r = x.toString();
                    }
                    js("copied(6," + (r.isEmpty() ? "null" : JSONObject.quote(r)) + ",'')");
                });
    }

    void fail(String t) {
        js("copied(null," + JSONObject.quote(t) + ")");
    }

    void incoming() {
        Intent i = waiting;
        waiting = null;
        if (i == null) return;
        List<Uri> u = new ArrayList<>();
        if (Intent.ACTION_VIEW.equals(i.getAction()) && i.getData() != null) u.add(i.getData());
        if (Intent.ACTION_SEND.equals(i.getAction())
                && i.getParcelableExtra(Intent.EXTRA_STREAM) != null)
            u.add(i.getParcelableExtra(Intent.EXTRA_STREAM));
        if (Intent.ACTION_SEND_MULTIPLE.equals(i.getAction())) {
            ArrayList<Uri> m = i.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
            if (m != null && !m.isEmpty()) add(m);
            return;
        }
        if (!u.isEmpty()) take(u, SCAN);
    }

    @Override
    protected void onActivityResult(int what, int res, Intent d) {
        super.onActivityResult(what, res, d);
        if (what == PHOTO) {
            shotDone(res);
            return;
        }
        if (res != RESULT_OK || d == null) return;
        List<Uri> u = new ArrayList<>();
        ClipData c = d.getClipData();
        if (c != null) for (int k = 0; k < c.getItemCount(); k++) u.add(c.getItemAt(k).getUri());
        else if (d.getData() != null) u.add(d.getData());
        if (u.isEmpty()) return;
        if (what == SAVE) save(u.get(0));
        else if (what == ADD) add(u);
        else take(u, what);
    }

    String[] about(Uri u) {
        String n = null;
        long z = 0;
        try (Cursor c = getContentResolver().query(u, null, null, null, null)) {
            if (c != null && c.moveToFirst()) {
                int a = c.getColumnIndex(OpenableColumns.DISPLAY_NAME),
                        b = c.getColumnIndex(OpenableColumns.SIZE);
                if (a >= 0) n = c.getString(a);
                if (b >= 0 && !c.isNull(b)) z = c.getLong(b);
            }
        } catch (RuntimeException e) {
            /* name unknown */
        }
        if (n == null) n = "scan";
        n = n.replaceAll("[/\\\\\\x00]", "_");
        String t = getContentResolver().getType(u);
        if ("application/pdf".equals(t) && !n.toLowerCase(Locale.ROOT).endsWith(".pdf"))
            n += ".pdf";
        else if (t != null && t.startsWith("image/") && !n.contains("."))
            n += "." + t.substring(6).replace("jpeg", "jpg");
        return new String[] {n, "" + z};
    }

    static void wipe(File f) {
        File[] L = f.listFiles();
        if (L != null) for (File x : L) wipe(x);
        f.delete();
    }

    /** chosen files are copied into the app's own space; the originals are only read */
    void take(List<Uri> U, int what) {
        pool.execute(
                () -> {
                    try {
                        if (new JSONObject(call("status", "{}"))
                                .getJSONObject("ok")
                                .getBoolean("busy"))
                            throw new IOException("Wait until the current work is finished.");
                        File dir =
                                new File(
                                        what == TEXT ? getCacheDir() : getFilesDir(),
                                        what == MODEL
                                                ? "model-new"
                                                : what == TEXT ? "text" : "scan");
                        wipe(dir);
                        dir.mkdirs();
                        JSONArray P = new JSONArray();
                        String first = null;
                        for (Uri u : U) {
                            String[] a = about(u);
                            long z = Long.parseLong(a[1]);
                            if (what == MODEL && !a[0].toLowerCase(Locale.ROOT).endsWith(".gguf"))
                                throw new IOException(
                                        "Choose the Qwen3 GGUF file or both GLM-OCR GGUF files.");
                            if (z > dir.getUsableSpace() - 100_000_000L)
                                throw new IOException(
                                        "There is not enough free space on this device.");
                            File f = new File(dir, a[0]);
                            for (int q = 2; f.exists(); q++) f = new File(dir, q + "_" + a[0]);
                            js("copying(" + JSONObject.quote(a[0]) + ",0," + z + ")");
                            try (InputStream i = getContentResolver().openInputStream(u);
                                    OutputStream o = new FileOutputStream(f)) {
                                copy(i, o, a[0], z);
                            }
                            if (what == SCAN) f = new File(dir, readable(f));
                            P.put(f.getPath());
                            if (first == null) first = a[0].replaceAll("\\.[^.]*$", "");
                        }
                        String r =
                                what == SCAN
                                        ? call(
                                                "open",
                                                new JSONObject()
                                                        .put("paths", P)
                                                        .put("name", first)
                                                        .toString())
                                        : what == TEXT
                                                ? call(
                                                        "text",
                                                        new JSONObject()
                                                                .put("path", P.get(0))
                                                                .toString())
                                                : call(
                                                        "model",
                                                        new JSONObject()
                                                                .put("path", dir.getPath())
                                                                .toString());
                        JSONObject j = new JSONObject(r);
                        if (j.has("error")) throw new IOException(j.getString("error"));
                        js("copied(" + what + ",null," + JSONObject.quote(first) + ")");
                    } catch (Throwable e) {
                        fail(e.getMessage() == null ? e.toString() : e.getMessage());
                    }
                });
    }

    void save(Uri u) {
        pool.execute(
                () -> {
                    boolean zip = saveExt.equals(".handover");
                    String warning = "";
                    File f = new File(getCacheDir(), "export" + saveExt);
                    try {
                        if (zip) f = handover(true).get(0);
                        else if (saveExt.equals(".clean"))
                            f = new File(new JSONObject(call("cleanfile", "{}")).getString("ok"));
                        else {
                            JSONObject j =
                                    new JSONObject(
                                            call(
                                                    "export",
                                                    new JSONObject()
                                                            .put("path", f.getPath())
                                                            .toString()));
                            if (j.has("error")) throw new IOException(j.getString("error"));
                            warning = j.optString("ok", "");
                        }
                        try (InputStream i = new FileInputStream(f);
                                OutputStream o = getContentResolver().openOutputStream(u, "wt")) {
                            copy(i, o, null, 0);
                        }
                        js(
                                (zip ? "handed(" : "copied(" + SAVE + ",null,")
                                        + JSONObject.quote(about(u)[0] + (warning.isEmpty() ? "" : "\n" + warning))
                                        + ")");
                    } catch (Throwable e) {
                        fail(e.getMessage() == null ? e.toString() : e.getMessage());
                    } finally {
                        f.delete();
                    }
                });
    }
}
