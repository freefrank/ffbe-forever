package com.exvius.local;

import android.content.Context;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.DialogInterface;
import android.os.Environment;
import android.widget.Toast;
import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLConnection;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import org.json.JSONObject;

public final class LocalGameBridge {
    private static Context context;
    private static PyObject module;
    private static PyObject game;

    private LocalGameBridge() {}

    static synchronized void initialize(Context value) {
        context = value;
        DataUpdates.initialize(context);
        android.app.job.JobScheduler jobs = (android.app.job.JobScheduler)
            context.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        if (jobs != null) {
            for (android.app.job.JobInfo job : jobs.getAllPendingJobs()) {
                String service = job.getService().getClassName();
                if (service.startsWith("com.google.") || service.startsWith("androidx.work."))
                    jobs.cancel(job.getId());
            }
        }
        try {
            android.content.SharedPreferences sp = context.getSharedPreferences("chaquopy", 0);
            if (sp.getInt("exvius_offline_patch_ver", 0) < 10) {
                File bootstrapNative = new File(context.getFilesDir(), "chaquopy/bootstrap-native");
                if (bootstrapNative.exists()) {
                    deleteRecursively(bootstrapNative);
                }
                sp.edit().putInt("exvius_offline_patch_ver", 10).apply();
            }
        } catch (Throwable ignored) {}
    }

    private static void deleteRecursively(File file) {
        if (file.isDirectory()) {
            File[] children = file.listFiles();
            if (children != null) {
                for (File child : children) {
                    deleteRecursively(child);
                }
            }
        }
        file.delete();
    }

    public static boolean handles(String address) {
        try {
            URL url = new URL(address);
            return "http".equalsIgnoreCase(url.getProtocol()) ||
                "https".equalsIgnoreCase(url.getProtocol());
        } catch (Exception error) {
            return false;
        }
    }

    public static HttpURLConnection openConnection(String address) throws IOException {
        if (!handles(address)) throw new IOException("Not a local game request");
        return new LocalGameConnection(new URL(address));
    }

    public static HttpURLConnection openConnection(URL address) throws IOException {
        return openConnection(address.toString());
    }

    public static java.io.InputStream openStream(URL address) throws IOException {
        return openConnection(address).getInputStream();
    }

    public static int localDataState() {
        return context != null && context.getFilesDir().isDirectory() ? 1 : 0;
    }

    public static void installAssets(Context owner) { GameAssets.attach(owner); }

    public static String gameAssetsPath() { return GameAssets.archive(context).getAbsolutePath(); }

    /** Decode the original per-line CBC table without rebuilding Cipher per row. */
    public static String decodeGameTable(String path, String password, String iv) throws Exception {
        byte[] key = new byte[16];
        byte[] supplied = password.getBytes(java.nio.charset.StandardCharsets.UTF_8);
        System.arraycopy(supplied, 0, key, 0, Math.min(key.length, supplied.length));
        javax.crypto.Cipher cipher = javax.crypto.Cipher.getInstance("AES/CBC/PKCS5Padding");
        cipher.init(javax.crypto.Cipher.DECRYPT_MODE,
            new javax.crypto.spec.SecretKeySpec(key, "AES"),
            new javax.crypto.spec.IvParameterSpec(iv.getBytes(java.nio.charset.StandardCharsets.UTF_8)));
        File file = new File(path);
        StringBuilder result = new StringBuilder((int) Math.min(file.length(), Integer.MAX_VALUE - 8));
        try (java.io.BufferedReader input = new java.io.BufferedReader(new java.io.FileReader(file), 65536)) {
            String line;
            boolean first = true;
            while ((line = input.readLine()) != null) {
                byte[] plain = cipher.doFinal(android.util.Base64.decode(line, android.util.Base64.DEFAULT));
                // GL9 stores a second PKCS padding layer inside the CBC payload.
                // Match LapisJNI::unpaddingWithPKCSX, including its invalid marker.
                int padding = plain[plain.length - 1];
                if (padding > 0 && padding != 16 - (plain.length - padding) % 16) plain = new byte[1];
                else plain = java.util.Arrays.copyOf(plain, plain.length - padding);
                if (!first) result.append('\n');
                result.append(new String(plain, java.nio.charset.StandardCharsets.UTF_8));
                first = false;
            }
        }
        return result.toString();
    }

    public static void setLocalMediaSource(android.media.MediaPlayer player, Context owner,
                                            android.net.Uri address) throws IOException {
        String scheme = address.getScheme();
        if (scheme == null || "file".equalsIgnoreCase(scheme) ||
                "content".equalsIgnoreCase(scheme) || "android.resource".equalsIgnoreCase(scheme)) {
            player.setDataSource(owner, address);
            return;
        }
        File file = localFile(address.getPath());
        if (file == null) throw new IOException("Local movie file is unavailable");
        try (java.io.FileInputStream input = new java.io.FileInputStream(file)) {
            player.setDataSource(input.getFD());
        }
    }

    public static void configureWebView(android.webkit.WebView view) {
        android.webkit.WebSettings settings = view.getSettings();
        settings.setBlockNetworkLoads(true);
        if (android.os.Build.VERSION.SDK_INT >= 26) settings.setSafeBrowsingEnabled(false);
    }

    static File localFile(String path) throws IOException {
        if (context == null) return null;
        File root = context.getFilesDir().getCanonicalFile();
        String relative = android.net.Uri.decode(path);
        while (relative.startsWith("/")) relative = relative.substring(1);
        if (relative.startsWith("banner/")) relative = relative.substring(7);
        File file = new File(root, relative).getCanonicalFile();
        if (!file.getPath().startsWith(root.getPath() + File.separator))
            throw new IOException("Invalid local resource path");
        if (file.isFile()) return file;
        if (relative.startsWith("en/sd/static_banner/marquee/")) {
            file = new File(new File(root, "homeMarquee"), new File(relative).getName());
            if (file.isFile()) return file;
        }
        return null;
    }

    public static boolean existingFile(String address, String destination) {
        try {
            File source = localFile(new URL(address).getPath());
            return source != null && source.length() > 0 &&
                source.getCanonicalFile().equals(new File(destination).getCanonicalFile());
        } catch (IOException error) {
            return false;
        }
    }

    // A native file the installer still lacks: let the local engine produce it
    // from the bundled content (art by name, overlays, versioned tables).
    // Written atomically; false leaves the original missing-file path in place.
    public static synchronized boolean materializeFile(String address, String destination) {
        try {
            Response response = request("GET", new URL(address).getPath(), new byte[0],
                                        new java.util.HashMap<>());
            if (response.status != 200 || response.body.length == 0) return false;
            File target = new File(destination);
            File parent = target.getParentFile();
            if (parent != null && !parent.isDirectory() && !parent.mkdirs()) return false;
            File partial = new File(destination + ".local");
            try (java.io.FileOutputStream out = new java.io.FileOutputStream(partial)) {
                out.write(response.body);
            }
            return partial.renameTo(target);
        } catch (IOException | RuntimeException error) {
            return false;
        }
    }

    public static synchronized String materializedPath(String relative) {
        try {
            File existing = localFile(relative);
            if (existing != null) return existing.getAbsolutePath();
            if (context == null) return "";
            while (relative.startsWith("/")) relative = relative.substring(1);
            File root = context.getFilesDir().getCanonicalFile();
            File target = new File(root, relative).getCanonicalFile();
            if (!target.getPath().startsWith(root.getPath() + File.separator)) return "";
            return materializeFile("http://127.0.0.1/" + relative, target.getPath())
                ? target.getPath() : "";
        } catch (IOException error) {
            return "";
        }
    }

    public static android.webkit.WebResourceResponse webResource(String address) {
        if (!handles(address)) return null;
        try {
            HttpURLConnection connection = openConnection(address);
            int status = connection.getResponseCode();
            String mime = URLConnection.guessContentTypeFromName(new URL(address).getPath());
            if (mime == null) mime = "application/octet-stream";
            java.io.InputStream stream = status >= 400 ? connection.getErrorStream() : connection.getInputStream();
            if (stream == null) stream = new ByteArrayInputStream(new byte[0]);
            return new android.webkit.WebResourceResponse(mime, "UTF-8", status,
                status == 200 ? "OK" : "Local data unavailable", new LinkedHashMap<>(), stream);
        } catch (Exception error) {
            android.util.Log.e("ExviusLocal", "Local web resource failed", error);
            return new android.webkit.WebResourceResponse("text/plain", "UTF-8", 500,
                "Local data unavailable", new LinkedHashMap<>(), new ByteArrayInputStream(new byte[0]));
        }
    }

    public static void postLocalPage(android.webkit.WebView view, String address, byte[] body) {
        // WebView resource interception does not carry a POST body. Dispatch it
        // through the existing local handler before giving the page to WebView.
        new Thread(() -> {
            try {
                HttpURLConnection connection = openConnection(address);
                connection.setRequestMethod("POST");
                connection.setRequestProperty("Content-Type", "application/x-www-form-urlencoded");
                connection.getOutputStream().write(body);
                if (connection.getResponseCode() >= 400)
                    throw new IOException("Local page status " + connection.getResponseCode());
                String html;
                try (java.io.InputStream input = connection.getInputStream()) {
                    java.io.ByteArrayOutputStream output = new java.io.ByteArrayOutputStream();
                    byte[] buffer = new byte[8192];
                    int count;
                    while ((count = input.read(buffer)) != -1) output.write(buffer, 0, count);
                    html = output.toString("UTF-8");
                }
                final String page = html;
                view.post(() -> view.loadDataWithBaseURL(address, page, "text/html", "UTF-8", null));
            } catch (Exception error) {
                android.util.Log.e("ExviusLocal", "Local page failed", error);
                // Keep the original game's error callback and loading lifecycle.
                view.post(() -> {
                    if (android.os.Build.VERSION.SDK_INT >= 26)
                        view.getWebViewClient().onReceivedError(view, -1,
                            "Unable to load local game data.", address);
                    else view.loadDataWithBaseURL(address,
                        "<html><body>Unable to load local game data.</body></html>",
                        "text/html", "UTF-8", null);
                });
            }
        }, "ExviusLocalPage").start();
    }

    public static synchronized String summonArchive(String selection) {
        if (game == null) throw new IllegalStateException("Open the local game before selecting summons");
        return module.callAttr("summon_archive", game, selection).toString();
    }

    public static synchronized String eventArchive(String selection) {
        if (game == null) throw new IllegalStateException("Open the local game before selecting events");
        return module.callAttr("event_archive", game, selection).toString();
    }

    public static synchronized String shopArchive(String selection) {
        ensureGame();
        return module.callAttr("shop_archive", game, selection).toString();
    }

    public static synchronized boolean raidAction(String actor, int skill, String party) {
        if (game == null) return false;
        return module.callAttr("raid_action", game, actor, skill, party).toBoolean();
    }

    public static synchronized void ensureGame() {
        if (game != null) return;
        android.util.Log.i("LocalGameBridge", "ensureGame entered, context=" + context);
        if (context == null) throw new IllegalStateException("Local game provider is not ready");
        try {
            android.util.Log.i("LocalGameBridge", "checking Python.isStarted()...");
            if (!Python.isStarted()) {
                android.util.Log.i("LocalGameBridge", "starting Python...");
                Python.start(new AndroidPlatform(context));
                android.util.Log.i("LocalGameBridge", "Python started!");
            }
            android.util.Log.i("LocalGameBridge", "getting module android_game...");
            module = Python.getInstance().getModule("android_game");
            android.util.Log.i("LocalGameBridge", "got module android_game!");
            if (!DataUpdates.ready(context)) throw new IllegalStateException("Game data installation is not complete");
            android.util.Log.i("LocalGameBridge", "calling android_game.start()...");
            game = module.callAttr("start", new File(context.getFilesDir(), "exvius").getPath(),
                DataUpdates.dataRoot(context).getPath());
            android.util.Log.i("LocalGameBridge", "LocalGame started successfully!");
        } catch (Throwable t) {
            android.util.Log.e("LocalGameBridge", "ensureGame failed", t);
            throw t;
        }
    }

    // Title Continue/New Game: "status", "new", or "dialog"
    public static synchronized String titleAction(String action) {
        if ("dialog".equals(action) || "menu".equals(action) || "data_management".equals(action)) {
            showDataManagementDialog();
            return "{\"status\": \"dialog_shown\"}";
        }
        ensureGame();
        return module.callAttr("title_action", game, action).toString();
    }

    public static void showDataManagementDialog() {
        final Activity activity = DataUpdates.foreground != null ? DataUpdates.foreground.get() : null;
        if (activity == null) {
            android.util.Log.e("LocalGameBridge", "Cannot show Data Management dialog: foreground activity is null");
            return;
        }
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                String[] items = new String[] {
                    "Start New Game",
                    "Export Save (to Downloads)",
                    "Import Save (from Downloads/Backups)"
                };
                new AlertDialog.Builder(activity)
                    .setTitle("System")
                    .setItems(items, new DialogInterface.OnClickListener() {
                        @Override
                        public void onClick(DialogInterface dialog, int which) {
                            if (which == 0) {
                                promptNewGame(activity);
                            } else if (which == 1) {
                                performExport(activity);
                            } else if (which == 2) {
                                promptImport(activity);
                            }
                        }
                    })
                    .setNegativeButton("Cancel", null)
                    .show();
            }
        });
    }

    private static void promptNewGame(final Activity activity) {
        new AlertDialog.Builder(activity)
            .setTitle("Start a new game?")
            .setMessage("Are you sure you want to start a new game?\n\nYour current save will be backed up automatically in the backups folder, but active progress will be reset.")
            .setPositiveButton("Start New Game", new DialogInterface.OnClickListener() {
                @Override
                public void onClick(DialogInterface d, int w) {
                    try {
                        ensureGame();
                        module.callAttr("title_action", game, "new");
                        Toast.makeText(activity, "New game started! Tap anywhere to begin.", Toast.LENGTH_LONG).show();
                    } catch (Throwable t) {
                        Toast.makeText(activity, "Failed to start new game: " + t.getMessage(), Toast.LENGTH_LONG).show();
                    }
                }
            })
            .setNegativeButton("Cancel", null)
            .show();
    }

    private static File getActiveSaveFile(Activity activity) {
        try {
            ensureGame();
            PyObject res = module.callAttr("title_action", game, "get_state_file");
            if (res != null) {
                JSONObject json = new JSONObject(res.toString());
                String p = json.optString("path");
                if (p != null && !p.isEmpty()) {
                    return new File(p);
                }
            }
        } catch (Throwable t) {
            android.util.Log.w("LocalGameBridge", "getActiveSaveFile warning: " + t);
        }
        File campaign = new File(activity.getFilesDir(), "exvius/state/campaign.json");
        if (campaign.isFile()) return campaign;
        File state = new File(activity.getFilesDir(), "exvius/state/state.json");
        if (state.isFile()) return state;
        return campaign;
    }

    private static void performExport(final Activity activity) {
        try {
            ensureGame();
            try {
                module.callAttr("title_action", game, "save");
            } catch (Throwable t) {
                android.util.Log.w("LocalGameBridge", "title_action save warning: " + t);
            }
            File stateFile = getActiveSaveFile(activity);
            if (!stateFile.isFile()) {
                Toast.makeText(activity, "No active save file found to export.", Toast.LENGTH_LONG).show();
                return;
            }

            SimpleDateFormat sdf = new SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US);
            String filename = "FFBE_Save_" + sdf.format(new Date()) + ".json";

            // Always create an internal backup copy
            File backupDir = new File(activity.getFilesDir(), "exvius/state/backups");
            if (!backupDir.exists()) backupDir.mkdirs();
            copyFile(stateFile, new File(backupDir, filename));

            // Also copy to external app backups if accessible
            try {
                File extBackup = new File(activity.getExternalFilesDir(null), "backups");
                if (!extBackup.exists()) extBackup.mkdirs();
                copyFile(stateFile, new File(extBackup, filename));
            } catch (Throwable t) {
                android.util.Log.w("LocalGameBridge", "external backup copy warning: " + t);
            }

            // Export to public Downloads
            boolean exportedPublic = false;
            try {
                File downloadDir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
                if (!downloadDir.exists()) downloadDir.mkdirs();
                File dest = new File(downloadDir, filename);
                copyFile(stateFile, dest);
                exportedPublic = true;
            } catch (Throwable t) {
                android.util.Log.w("LocalGameBridge", "public Download export error: " + t);
            }

            if (exportedPublic) {
                Toast.makeText(activity, "Save exported to Downloads:\n" + filename, Toast.LENGTH_LONG).show();
            } else {
                Toast.makeText(activity, "Save exported to app backups:\n" + filename, Toast.LENGTH_LONG).show();
            }
        } catch (Throwable t) {
            android.util.Log.e("LocalGameBridge", "Export failed", t);
            Toast.makeText(activity, "Export failed: " + t.getMessage(), Toast.LENGTH_LONG).show();
        }
    }

    private static void promptImport(final Activity activity) {
        try {
            List<File> candidates = new ArrayList<>();
            File downloadDir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
            if (downloadDir.isDirectory()) {
                File[] dFiles = downloadDir.listFiles();
                if (dFiles != null) {
                    for (File f : dFiles) {
                        if (f.isFile() && f.getName().endsWith(".json") && f.getName().contains("FFBE")) {
                            candidates.add(f);
                        }
                    }
                }
            }
            File backupDir = new File(activity.getFilesDir(), "exvius/state/backups");
            if (backupDir.isDirectory()) {
                File[] bFiles = backupDir.listFiles();
                if (bFiles != null) {
                    for (File f : bFiles) {
                        if (f.isFile() && f.getName().endsWith(".json")) {
                            candidates.add(f);
                        }
                    }
                }
            }
            try {
                File extBackup = new File(activity.getExternalFilesDir(null), "backups");
                if (extBackup.isDirectory()) {
                    File[] ebFiles = extBackup.listFiles();
                    if (ebFiles != null) {
                        for (File f : ebFiles) {
                            if (f.isFile() && f.getName().endsWith(".json") && !candidates.contains(f)) {
                                candidates.add(f);
                            }
                        }
                    }
                }
            } catch (Throwable t) {}
            if (candidates.isEmpty()) {
                new AlertDialog.Builder(activity)
                    .setTitle("Import Save")
                    .setMessage("No .json save files found in Downloads or Backups.\n\nPlace an exported save into your Downloads folder to import it.")
                    .setPositiveButton("OK", null)
                    .show();
                return;
            }

            final List<File> validCandidates = candidates;
            String[] labels = new String[validCandidates.size()];
            for (int i = 0; i < validCandidates.size(); i++) {
                File f = validCandidates.get(i);
                labels[i] = f.getName() + " (" + (f.getParentFile().getName()) + ")";
            }

            new AlertDialog.Builder(activity)
                .setTitle("Select Save to Import")
                .setItems(labels, new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        confirmRestore(activity, validCandidates.get(which));
                    }
                })
                .setNegativeButton("Cancel", null)
                .show();
        } catch (Throwable t) {
            Toast.makeText(activity, "Import search failed: " + t.getMessage(), Toast.LENGTH_LONG).show();
        }
    }

    private static void confirmRestore(final Activity activity, final File source) {
        new AlertDialog.Builder(activity)
            .setTitle("Import this save?")
            .setMessage("Import " + source.getName() + "?\n\nYour current save will be backed up before replacing.")
            .setPositiveButton("Import", new DialogInterface.OnClickListener() {
                @Override
                public void onClick(DialogInterface d, int w) {
                    try {
                        ensureGame();
                        File dest = getActiveSaveFile(activity);
                        if (dest.isFile()) {
                            File backupDir = new File(activity.getFilesDir(), "exvius/state/backups");
                            if (!backupDir.exists()) backupDir.mkdirs();
                            File preImport = new File(backupDir, "pre_import_" + System.currentTimeMillis() + ".json");
                            copyFile(dest, preImport);
                        }
                        File parent = dest.getParentFile();
                        if (parent != null && !parent.exists()) parent.mkdirs();
                        copyFile(source, dest);
                        module.callAttr("title_action", game, "reload");
                        Toast.makeText(activity, "Save imported successfully!\nTap anywhere to play.", Toast.LENGTH_LONG).show();
                    } catch (Throwable t) {
                        Toast.makeText(activity, "Failed to import save: " + t.getMessage(), Toast.LENGTH_LONG).show();
                    }
                }
            })
            .setNegativeButton("Cancel", null)
            .show();
    }

    private static void copyFile(File src, File dest) throws IOException {
        try (FileInputStream in = new FileInputStream(src);
             FileOutputStream out = new FileOutputStream(dest)) {
            byte[] buf = new byte[8192];
            int len;
            while ((len = in.read(buf)) > 0) {
                out.write(buf, 0, len);
            }
        }
    }

    static synchronized Response request(String method, String path, byte[] body,
                                          Map<String, String> headers) throws IOException {
        try {
            ensureGame();
            PyObject result = module.callAttr("request", game, method, path, body,
                                               new JSONObject(headers).toString());
            Map<String, String> responseHeaders = new LinkedHashMap<>();
            for (Map.Entry<PyObject, PyObject> entry : result.get("headers").asMap().entrySet()) {
                responseHeaders.put(entry.getKey().toString(), entry.getValue().toString());
            }
            int status = result.get("status").toInt();
            if (status >= 400) {
                String resource = path.split("\\?", 2)[0];
                android.util.Log.w("ExviusLocal", "Local content unavailable: " +
                    status + " " + method + " " + resource);
            }
            return new Response(status, responseHeaders,
                                result.get("body").toJava(byte[].class));
        } catch (Throwable error) {
            android.util.Log.e("LocalGameBridge", "The local game request failed", error);
            throw new IOException("The local game request failed", error);
        }
    }

    static final class Response {
        final int status;
        final Map<String, String> headers;
        final byte[] body;
        Response(int code, Map<String, String> fields, byte[] content) {
            status = code;
            headers = fields;
            body = content;
        }
    }
}
