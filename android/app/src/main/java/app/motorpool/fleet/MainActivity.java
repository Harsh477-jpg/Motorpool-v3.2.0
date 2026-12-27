package app.motorpool.fleet;

import android.annotation.SuppressLint;
import android.annotation.TargetApi;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.graphics.Bitmap;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.webkit.CookieManager;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.SslErrorHandler;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.ArrayList;
import java.util.List;

import javax.net.ssl.SSLException;

/** The whole fleet website, and the first screen that asks for its address. */
public class MainActivity extends Activity {
    static final String DASHBOARD = "app.motorpool.fleet.DASHBOARD", ADDRESS = "app.motorpool.fleet.ADDRESS";
    private static final int PICK = 1;
    private static final int ENGINE = 111; // the oldest browser engine that the website's build supports

    private Store store;
    private Address site;
    private WebView web;
    private ValueCallback<Uri[]> picking;
    private boolean failed;

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        store = Store.get(this);
        site = store.site();
        if (saved == null) CameraFile.file(this).delete(); // a photo of someone's papers has no reason to stay
        setContentView(R.layout.main);
        findViewById(R.id.connect).setOnClickListener(v -> connect());
        findViewById(R.id.cancel).setOnClickListener(v -> visible(R.id.connect_page, false));
        findViewById(R.id.retry).setOnClickListener(v -> load(web == null || web.getUrl() == null ? site.origin : web.getUrl()));
        findViewById(R.id.change).setOnClickListener(v -> ask());
        ((EditText) findViewById(R.id.address)).setOnEditorActionListener((v, action, key) -> {
            if (action == EditorInfo.IME_ACTION_GO) connect();
            return action == EditorInfo.IME_ACTION_GO;
        });
        boolean asked = DASHBOARD.equals(getIntent().getAction()) || ADDRESS.equals(getIntent().getAction());
        if (site == null && store.device() != null && !asked) { // this phone belongs to a driver
            startActivity(new Intent(this, TripActivity.class));
            finish();
            return;
        }
        if (site == null) site = builtIn(); // not saved, so a later version of the app can bring another one
        if (saved == null) offer(getIntent());
        if (site == null || ADDRESS.equals(getIntent().getAction())) ask();
        if (site == null) return;
        createWeb();
        if (saved == null || web.restoreState(saved) == null) load(site.origin);
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (ADDRESS.equals(intent.getAction())) ask();
        offer(intent);
    }

    @Override protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        if (web != null && !failed) web.saveState(out);
    }

    // ---------- Address ----------

    private void ask() {
        EditText field = findViewById(R.id.address);
        Address known = site != null ? site : store.device(); // a driver who opens the website is on the same one
        if (known != null) field.setText(known.origin);
        problem(null);
        visible(R.id.cancel, site != null);
        visible(R.id.connect_page, true);
    }

    /** The address that this copy of the app was built with, if any. */
    private Address builtIn() {
        try {
            return Address.parse(getString(R.string.site));
        } catch (Address.Refused e) {
            return null;
        }
    }

    /** From the button on the sign-in page. Any web page can do this, so the person decides. */
    private void offer(Intent intent) {
        Uri link = intent.getData();
        if (link == null || !link.isHierarchical() || !"site".equals(link.getHost())) return;
        Address a;
        try {
            a = Address.parse(link.getQueryParameter("server"));
        } catch (Address.Refused e) {
            Toast.makeText(this, explain(this, e.problem), Toast.LENGTH_LONG).show();
            return;
        }
        if (site != null && site.origin.equals(a.origin)) return;
        new AlertDialog.Builder(this).setTitle(getString(R.string.site_ask, a.host)).setMessage(R.string.site_ask_text).setNegativeButton(R.string.cancel, null)
            .setPositiveButton(R.string.connect, (d, w) -> {
                ask();
                ((EditText) findViewById(R.id.address)).setText(a.origin);
                connect();
            }).show();
    }

    private void connect() {
        if (!findViewById(R.id.connect).isEnabled()) return; // the keyboard's Go key can come twice
        Address a;
        try {
            a = Address.parse(((EditText) findViewById(R.id.address)).getText().toString());
        } catch (Address.Refused e) {
            problem(explain(this, e.problem));
            return;
        }
        problem(null);
        busy(true);
        new Thread(() -> {
            String wrong;
            try {
                wrong = Server.isMotorpool(a) ? null : getString(R.string.not_motorpool, a.host);
            } catch (SSLException e) {
                wrong = getString(R.string.no_trust, a.host);
            } catch (IOException e) {
                wrong = getString(R.string.no_answer, a.host);
            }
            String result = wrong;
            runOnUiThread(() -> {
                if (isDestroyed()) return;
                busy(false);
                if (result != null) problem(result);
                else if (a.hasDevice()) driver(a);
                else use(a);
            });
        }).start();
    }

    private void use(Address a) {
        getSystemService(InputMethodManager.class).hideSoftInputFromWindow(findViewById(R.id.address).getWindowToken(), 0);
        store.site(a);
        site = a;
        visible(R.id.connect_page, false);
        createWeb();
        load(a.origin);
        if (!a.encrypted()) Toast.makeText(this, R.string.connect_open, Toast.LENGTH_LONG).show();
    }

    private void driver(Address a) {
        startActivity(new Intent(Intent.ACTION_VIEW, new Uri.Builder().scheme("motorpool").authority("trip").appendQueryParameter("server", a.origin).appendQueryParameter("id", a.deviceId).appendQueryParameter("key", a.deviceKey).build(), this, TripActivity.class));
        if (site == null) finish();
        else visible(R.id.connect_page, false);
    }

    static String explain(Context c, Address.Problem p) {
        switch (p) {
            case EMPTY: return c.getString(R.string.bad_empty);
            case NOT_ENCRYPTED: return c.getString(R.string.bad_http);
            case BAD_LINK: return c.getString(R.string.bad_link);
            default: return c.getString(R.string.bad_address);
        }
    }

    private void problem(String text) {
        ((TextView) findViewById(R.id.problem)).setText(text);
        visible(R.id.problem, text != null);
    }

    private void busy(boolean on) {
        Button button = findViewById(R.id.connect);
        button.setEnabled(!on);
        button.setText(on ? R.string.connecting : R.string.connect);
    }

    // ---------- Website ----------

    @SuppressLint("SetJavaScriptEnabled") // only this company's own site opens here
    private void createWeb() {
        ViewGroup frame = findViewById(R.id.web);
        frame.removeAllViews();
        if (web != null) web.destroy();
        web = new WebView(this);
        frame.addView(web, new ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setUserAgentString(s.getUserAgentString() + " MotorpoolAndroid/1.1");
        web.setWebViewClient(new Pages());
        web.setWebChromeClient(new Extras());
        PackageInfo engine = WebView.getCurrentWebViewPackage();
        if (engine != null && Integer.parseInt("0" + engine.versionName.split("\\D", 2)[0]) < ENGINE) new AlertDialog.Builder(this).setMessage(R.string.old_engine).setPositiveButton(android.R.string.ok, null).show();
        web.setDownloadListener((url, agent, disposition, mime, length) -> download(url, disposition, mime));
    }

    private void load(String url) {
        failed = false;
        visible(R.id.offline, false);
        web.loadUrl(url);
    }

    private void offline(int title, String reason) {
        failed = true;
        ((TextView) findViewById(R.id.offline_heading)).setText(title);
        ((TextView) findViewById(R.id.reason)).setText(reason);
        visible(R.id.offline, true);
    }

    private final class Pages extends WebViewClient {
        @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            Uri uri = request.getUrl();
            if (site.owns(uri.toString())) return false;
            String scheme = String.valueOf(uri.getScheme());
            if (uri.toString().equals("motorpool://address")) ask();
            else if (scheme.equals("motorpool")) startActivity(new Intent(Intent.ACTION_VIEW, uri, MainActivity.this, TripActivity.class));
            else if (scheme.equals("https") || scheme.equals("http") || scheme.equals("mailto") || scheme.equals("tel")) {
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, uri));
                } catch (ActivityNotFoundException e) {
                    Toast.makeText(MainActivity.this, R.string.no_app, Toast.LENGTH_LONG).show();
                }
            }
            return true;
        }

        @Override public void onPageStarted(WebView view, String url, Bitmap icon) { visible(R.id.loading, true); }
        @Override public void onPageFinished(WebView view, String url) { visible(R.id.loading, false); }

        @Override public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
            if (request.isForMainFrame()) offline(R.string.offline_title, getString(R.string.no_answer, site.host));
        }

        @Override public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
            handler.cancel();
            offline(R.string.offline_title, getString(R.string.no_trust, site.host));
        }

        @Override public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
            createWeb(); // otherwise Android closes the whole app
            if (detail.didCrash()) offline(R.string.stopped_title, getString(R.string.page_stopped));
            else load(site.origin); // Android needed the memory
            return true;
        }
    }

    private final class Extras extends WebChromeClient {
        @Override public void onProgressChanged(WebView view, int percent) { ((ProgressBar) findViewById(R.id.loading)).setProgress(percent); }

        @Override public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
            if (picking != null) picking.onReceiveValue(null);
            picking = callback;
            List<String> types = new ArrayList<>();
            boolean photos = false;
            for (String type : params.getAcceptTypes()) {
                for (String t : type.split(",")) {
                    if (t.contains("/")) types.add(t.trim()); // file endings such as .xlsx have no reliable type on phones
                    photos |= t.trim().startsWith("image/");
                }
            }
            Intent files = new Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
            if (!types.isEmpty()) files.putExtra(Intent.EXTRA_MIME_TYPES, types.toArray(new String[0]));
            Intent choice = Intent.createChooser(files, getString(R.string.choose_file));
            if (photos) {
                File old = CameraFile.file(MainActivity.this);
                if (old.exists() && !old.delete()) return cancelPick();
                Intent camera = new Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT, CameraFile.URI).addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION);
                camera.setClipData(ClipData.newRawUri("", CameraFile.URI));
                choice.putExtra(Intent.EXTRA_INITIAL_INTENTS, new Intent[] {camera});
            }
            try {
                startActivityForResult(choice, PICK);
            } catch (ActivityNotFoundException e) {
                return cancelPick();
            }
            return true;
        }

        private boolean cancelPick() {
            picking = null;
            return false;
        }
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        if (request != PICK || picking == null) return;
        Uri[] chosen = null;
        if (result == RESULT_OK) {
            Uri file = data == null ? null : data.getData();
            if (file != null) chosen = "content".equals(file.getScheme()) ? new Uri[] {file} : null; // never a path another app made up
            else if (CameraFile.file(this).length() > 0) chosen = new Uri[] {CameraFile.URI};
        }
        picking.onReceiveValue(chosen);
        picking = null;
    }

    private void download(String url, String disposition, String mime) {
        if (!site.owns(url)) return;
        String name = URLUtil.guessFileName(url, disposition, mime), cookie = CookieManager.getInstance().getCookie(url);
        Toast.makeText(this, getString(R.string.downloading, name), Toast.LENGTH_SHORT).show();
        if (Build.VERSION.SDK_INT < 29) { // the app may not write to Downloads itself there
            DownloadManager.Request r = new DownloadManager.Request(Uri.parse(url)).setMimeType(mime).setTitle(name).setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
            if (cookie != null) r.addRequestHeader("Cookie", cookie);
            r.setDestinationInExternalFilesDir(this, Environment.DIRECTORY_DOWNLOADS, name);
            getSystemService(DownloadManager.class).enqueue(r);
            return;
        }
        Context app = getApplicationContext();
        new Thread(() -> {
            boolean saved = save(app, url, cookie, name, mime);
            runOnUiThread(() -> Toast.makeText(app, app.getString(saved ? R.string.downloaded : R.string.download_failed, name), Toast.LENGTH_LONG).show());
        }).start();
    }

    /** Android's own download service would wait on an office network that has no internet. */
    @TargetApi(29)
    private static boolean save(Context app, String url, String cookie, String name, String mime) {
        ContentResolver files = app.getContentResolver();
        ContentValues row = new ContentValues();
        row.put(MediaStore.Downloads.DISPLAY_NAME, name);
        row.put(MediaStore.Downloads.MIME_TYPE, mime);
        row.put(MediaStore.Downloads.IS_PENDING, 1);
        Uri file = null;
        try {
            HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
            c.setConnectTimeout(15000);
            c.setReadTimeout(60000);
            c.setInstanceFollowRedirects(false);
            if (cookie != null) c.setRequestProperty("Cookie", cookie);
            if (c.getResponseCode() != 200) return false;
            file = files.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, row);
            if (file == null) return false;
            try (InputStream in = c.getInputStream(); OutputStream out = files.openOutputStream(file)) {
                byte[] part = new byte[16384];
                for (int n; (n = in.read(part)) > 0; ) out.write(part, 0, n);
            }
            row.clear();
            row.put(MediaStore.Downloads.IS_PENDING, 0);
            files.update(file, row, null, null);
            return true;
        } catch (IOException | RuntimeException e) {
            if (file != null) files.delete(file, null, null); // half a file is worse than none
            return false;
        }
    }

    // ---------- Phone ----------

    @Override public void onBackPressed() {
        boolean asking = findViewById(R.id.connect_page).getVisibility() == View.VISIBLE;
        if (asking && site != null) visible(R.id.connect_page, false);
        else if (!asking && web != null && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    @Override protected void onPause() {
        super.onPause();
        CookieManager.getInstance().flush(); // so a sign-in survives if Android closes the app
    }

    @Override protected void onDestroy() {
        if (web != null) web.destroy();
        super.onDestroy();
    }

    private void visible(int id, boolean on) { findViewById(id).setVisibility(on ? View.VISIBLE : View.GONE); }
}
