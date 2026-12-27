package app.motorpool.fleet;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.text.format.DateFormat;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;

import java.util.Date;

/** The driver's screen. It needs no account: the link holds the vehicle's own key. */
public class TripActivity extends Activity {
    private final Handler clock = new Handler(Looper.getMainLooper());
    private Store store;
    private boolean pasting;
    private String error; // from this screen, not from the trip
    private int refused; // seconds
    private Server.Sent known = Server.Sent.ALL;

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        store = Store.get(this);
        setContentView(R.layout.trip);
        findViewById(R.id.action).setOnClickListener(v -> act());
        findViewById(R.id.settings).setOnClickListener(v -> startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", getPackageName(), null))));
        findViewById(R.id.other).setOnClickListener(v -> { pasting = !pasting; error = null; show(); });
        findViewById(R.id.dashboard).setOnClickListener(v -> startActivity(new Intent(this, MainActivity.class).setAction(MainActivity.DASHBOARD)));
        if (saved == null) open(getIntent());
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        open(intent);
    }

    private void open(Intent intent) {
        Uri link = intent.getData();
        if (link == null || !link.isHierarchical()) return;
        try {
            offer(Address.link(link.getQueryParameter("server"), link.getQueryParameter("id"), link.getQueryParameter("key")));
        } catch (Address.Refused e) {
            error = MainActivity.explain(this, e.problem);
        }
    }

    /** Any web page can open this screen, so the driver decides who gets to see their trips. */
    private void offer(Address a) {
        Address now = store.device();
        boolean same = now != null && now.origin.equals(a.origin) && now.deviceId.equals(a.deviceId);
        if (same) accept(a);
        else if (store.active()) error = getString(R.string.trip_busy);
        else new AlertDialog.Builder(this).setTitle(getString(R.string.trip_ask, a.host)).setMessage(getString(R.string.trip_ask_text, a.host))
            .setPositiveButton(R.string.trip_accept, (d, w) -> accept(a)).setNegativeButton(R.string.cancel, null).show();
    }

    private void accept(Address a) {
        store.device(a);
        pasting = false;
        error = null;
        identify();
        show();
    }

    private void identify() {
        Address device = store.device();
        if (device == null) return;
        new Thread(() -> {
            Server.Sent answer = Server.identify(store, device);
            if (!store.active()) Server.flush(store);
            clock.post(() -> { known = answer; show(); });
        }).start();
    }

    private void act() {
        error = null;
        if (pasting || store.device() == null) {
            try {
                Address a = Address.parse(((EditText) findViewById(R.id.link)).getText().toString());
                if (a.hasDevice()) offer(a);
                else error = getString(R.string.bad_link);
            } catch (Address.Refused e) {
                error = MainActivity.explain(this, e.problem);
            }
        } else if (store.notice() != null) {
            acceptNotice();
        } else if (store.vehicle() == null) { // never reached the site, so the notice is still unknown
            if (known == Server.Sent.ALL || known == Server.Sent.NO_SIGNAL) error = getString(R.string.notice_offline);
            identify();
        } else if (store.active()) {
            synchronized (TripService.class) { TripService.end(this); }
        } else if (TripService.allowed(this)) start();
        else requestPermissions(Build.VERSION.SDK_INT >= 33
            ? new String[] {Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION, Manifest.permission.POST_NOTIFICATIONS}
            : new String[] {Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION}, 1);
        show();
    }

    private void acceptNotice() {
        Address device = store.device();
        findViewById(R.id.action).setEnabled(false);
        new Thread(() -> {
            boolean arrived = Server.accept(store, device);
            Server.Sent answer = arrived ? Server.identify(store, device) : null;
            if (arrived) Server.flush(store); // readings of a running trip may have waited for this
            runOnUiThread(() -> {
                findViewById(R.id.action).setEnabled(true);
                if (arrived) known = answer;
                else error = getString(R.string.notice_failed);
                show();
            });
        }).start();
    }

    private void start() {
        TripService.latest = null;
        TripService.start(this);
    }

    @Override public void onRequestPermissionsResult(int code, String[] names, int[] results) {
        if (names.length == 0) return; // the question was interrupted
        if (TripService.allowed(this)) start();
        else error = getString(R.string.need_location);
        show();
    }

    @Override protected void onResume() {
        super.onResume();
        if (store.active() && TripService.allowed(this)) TripService.start(this); // Android may have stopped it. Starting twice does nothing.
        identify();
        tick();
    }

    @Override protected void onPause() {
        super.onPause();
        clock.removeCallbacksAndMessages(null);
    }

    private void tick() {
        show();
        // The vehicle may have been given to another driver, who has not accepted the notice yet.
        if (TripService.trouble == TripService.Trouble.REFUSED && ++refused % 10 == 1) identify();
        clock.postDelayed(this::tick, 1000);
    }

    private void show() {
        Address device = store.device();
        boolean on = store.active(), link = device == null || pasting, notice = !link && store.notice() != null;
        Reading last = TripService.latest;
        text(R.id.vehicle, link || store.vehicle() == null ? getString(R.string.trip_title) : store.vehicle());
        text(R.id.plate, link ? "" : store.plate());
        text(R.id.speed, on && last != null ? getString(R.string.trip_speed, Math.round(last.speedKmh)) : "");
        text(R.id.text, link ? getString(R.string.trip_none) : notice ? getString(R.string.notice_intro) : !on ? getString(R.string.trip_idle)
            : last == null ? (TripService.trouble == TripService.Trouble.NONE ? getString(R.string.trip_waiting) : "") : getString(R.string.trip_on) + "\n" + getString(R.string.trip_last, DateFormat.getTimeFormat(this).format(new Date(last.at))));
        text(R.id.problem, error != null ? error : link || notice ? "" : trouble(on));
        int waiting = link ? 0 : store.waiting();
        text(R.id.queue, waiting > 2 ? getResources().getQuantityString(R.plurals.queue, waiting, waiting) : "");
        text(R.id.site, link ? "" : getString(R.string.trip_site, device.host));
        Button action = findViewById(R.id.action);
        text(R.id.notice, notice ? store.notice() : "");
        text(R.id.notice_for, !notice ? "" : store.driver() == null ? getString(R.string.notice_saved) : getString(R.string.notice_saved_for, store.driver()));
        action.setText(link ? R.string.connect : notice ? R.string.notice_accept : on ? R.string.trip_end : R.string.trip_start);
        action.setBackgroundResource(on && !link && !notice ? R.drawable.button_stop : R.drawable.button_primary);
        visible(R.id.link, link);
        visible(R.id.settings, error != null && error.equals(getString(R.string.need_location)));
        visible(R.id.other, device != null && !on);
        ((Button) findViewById(R.id.other)).setText(pasting ? R.string.cancel : R.string.trip_other);
    }

    private String trouble(boolean on) {
        TripService.Trouble t = on ? TripService.trouble : TripService.Trouble.NONE;
        if (t == TripService.Trouble.LOCATION_OFF) return getString(R.string.problem_off);
        if (t == TripService.Trouble.MOCK) return getString(R.string.problem_mock);
        if (t == TripService.Trouble.KEY || known == Server.Sent.KEY_REFUSED) return getString(R.string.problem_key);
        if (t == TripService.Trouble.REFUSED || known == Server.Sent.VEHICLE_REFUSED) return Server.detail != null ? Server.detail : getString(R.string.problem_refused);
        return "";
    }

    /** Leaves an unchanged text alone, or screen readers would repeat it every second. */
    private void text(int id, String value) {
        TextView view = findViewById(id);
        if (!view.getText().toString().equals(value)) view.setText(value);
        visible(id, !value.isEmpty());
    }

    private void visible(int id, boolean on) { findViewById(id).setVisibility(on ? View.VISIBLE : View.GONE); }
}
