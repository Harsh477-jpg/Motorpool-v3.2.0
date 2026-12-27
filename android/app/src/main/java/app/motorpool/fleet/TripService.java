package app.motorpool.fleet;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.os.PowerManager;
import android.os.SystemClock;

/** Records a trip. It keeps running with the screen off, and its notification shows for as long as it does. */
public class TripService extends Service implements LocationListener {
    enum Trouble { NONE, KEY, REFUSED, LOCATION_OFF, MOCK }

    private static final long EVERY = 5000, RETRY = 15000, STALE = 10000, REPEAT_MOCK = 60000;
    private static final String CHANNEL = "trip";

    static volatile Trouble trouble = Trouble.NONE;
    static volatile Reading latest; // null until this trip has a position

    private HandlerThread thread;
    private Handler worker;
    private PowerManager.WakeLock awake;
    private Reading previous;
    private long heard, mockTold;
    private boolean started;

    /** Only from a screen. Android would refuse it from the background. */
    static void start(Context context) {
        Store.get(context).active(true);
        context.startService(new Intent(context, TripService.class));
    }

    /** Works without the service too, such as after Android stopped it. */
    static void end(Context context) {
        Store store = Store.get(context);
        store.active(false);
        context.stopService(new Intent(context, TripService.class));
        Reading last = store.last();
        if (last != null && last.ignition) store.keep(last.end(System.currentTimeMillis()));
        latest = null;
        trouble = Trouble.NONE;
        SendJob.plan(context); // for when there is no signal now
        new Thread(() -> Server.flush(store)).start();
    }

    static boolean allowed(Context context) { return context.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED; }

    @Override public IBinder onBind(Intent intent) { return null; }

    @Override public int onStartCommand(Intent intent, int flags, int id) {
        if (started) return START_STICKY;
        if (!Store.get(this).active()) { // the trip ended while Android was restarting this
            stopSelf();
            return START_NOT_STICKY;
        }
        try {
            if (Build.VERSION.SDK_INT >= 29) startForeground(1, notification(getString(R.string.notice_text)), ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION);
            else startForeground(1, notification(getString(R.string.notice_text)));
        } catch (RuntimeException e) { // Android allows location only for a trip that is started from the screen
            getSystemService(NotificationManager.class).notify(2, notification(getString(R.string.problem_stopped)));
            stopSelf();
            return START_NOT_STICKY;
        }
        started = true;
        getSystemService(NotificationManager.class).cancel(2);
        latest = null;
        trouble = Trouble.NONE;
        awake = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "motorpool:trip");
        awake.acquire(24 * 3600_000L);
        thread = new HandlerThread("trip");
        thread.start();
        worker = new Handler(thread.getLooper());
        listen();
        worker.post(this::send);
        return START_STICKY;
    }

    @SuppressLint("MissingPermission") // startForeground above fails without it
    private void listen() {
        LocationManager manager = getSystemService(LocationManager.class);
        // Android's own mix of satellites and networks where the phone has it, otherwise satellites.
        String provider = Build.VERSION.SDK_INT >= 31 && manager.hasProvider(LocationManager.FUSED_PROVIDER) ? LocationManager.FUSED_PROVIDER : LocationManager.GPS_PROVIDER;
        if (!manager.getAllProviders().contains(provider)) {
            trouble = Trouble.LOCATION_OFF;
            return;
        }
        if (Build.VERSION.SDK_INT >= 31) {
            android.location.LocationRequest request = new android.location.LocationRequest.Builder(EVERY).setQuality(android.location.LocationRequest.QUALITY_HIGH_ACCURACY).build();
            manager.requestLocationUpdates(provider, request, worker::post, this);
        } else manager.requestLocationUpdates(provider, EVERY, 0, this, thread.getLooper());
        if (Build.VERSION.SDK_INT >= 28 && !manager.isLocationEnabled()) trouble = Trouble.LOCATION_OFF;
    }

    @Override public void onLocationChanged(Location l) {
        long clock = SystemClock.elapsedRealtime();
        if (!started || clock - l.getElapsedRealtimeNanos() / 1_000_000 > STALE) return; // remembered from before the trip
        boolean mock = Build.VERSION.SDK_INT >= 31 ? l.isMock() : l.isFromMockProvider();
        Store store = Store.get(this);
        if (mock) {
            trouble = Trouble.MOCK;
            latest = null;
            if (mockTold != 0 && clock - mockTold < REPEAT_MOCK) return;
            mockTold = clock;
        } else {
            if (heard != 0 && clock - heard < EVERY - 500) return;
        }
        Reading r = Reading.of(System.currentTimeMillis(), l.getLatitude(), l.getLongitude(), l.hasAccuracy() ? l.getAccuracy() : 0, l.hasSpeed() ? (double) l.getSpeed() : null, l.hasBearing() ? (double) l.getBearing() : null, mock, previous);
        if (r == null) return;
        if (!mock) {
            heard = clock;
            previous = latest = r;
            if (trouble == Trouble.MOCK || trouble == Trouble.LOCATION_OFF) trouble = Trouble.NONE;
        }
        synchronized (TripService.class) {
            if (store.active()) store.keep(r); // not after the driver tapped End trip
        }
        send();
    }

    private void send() {
        worker.removeCallbacksAndMessages(this);
        Server.Sent sent = Server.flush(Store.get(this));
        if (sent == Server.Sent.KEY_REFUSED) trouble = Trouble.KEY;
        else if (sent == Server.Sent.VEHICLE_REFUSED) trouble = Trouble.REFUSED;
        else if (sent == Server.Sent.ALL && (trouble == Trouble.KEY || trouble == Trouble.REFUSED)) trouble = Trouble.NONE;
        worker.postAtTime(this::send, this, SystemClock.uptimeMillis() + RETRY);
    }

    @Override public void onProviderDisabled(String provider) { trouble = Trouble.LOCATION_OFF; }
    @Override public void onProviderEnabled(String provider) { if (trouble == Trouble.LOCATION_OFF) trouble = Trouble.NONE; }
    @Override public void onStatusChanged(String provider, int status, Bundle extras) { } // older phones call it

    private Notification notification(String text) {
        NotificationManager notices = getSystemService(NotificationManager.class);
        notices.createNotificationChannel(new NotificationChannel(CHANNEL, getString(R.string.channel_trip), NotificationManager.IMPORTANCE_LOW));
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, TripActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder b = new Notification.Builder(this, CHANNEL).setSmallIcon(R.drawable.ic_arrow).setContentTitle(getString(R.string.notice_title)).setContentText(text).setContentIntent(open).setColor(getColor(R.color.blue)).setShowWhen(false);
        if (Build.VERSION.SDK_INT >= 31) b.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE);
        return b.build();
    }

    @Override public void onDestroy() {
        if (started) {
            started = false;
            getSystemService(LocationManager.class).removeUpdates(this);
            thread.quitSafely();
            if (awake.isHeld()) awake.release();
        }
        super.onDestroy();
    }
}
