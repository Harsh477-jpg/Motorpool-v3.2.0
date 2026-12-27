package app.motorpool.fleet;

import android.content.ContentValues;
import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;

/** What the app remembers. Readings wait here until the server has them, so a dead spot loses nothing. */
final class Store extends SQLiteOpenHelper {
    private static final int MAX_WAITING = 20000; // more than a day without signal
    private static Store only;

    static final class Waiting {
        final long id;
        final String body;
        Waiting(long id, String body) { this.id = id; this.body = body; }
    }

    private final SharedPreferences prefs;

    static synchronized Store get(Context context) {
        if (only == null) only = new Store(context.getApplicationContext());
        return only;
    }

    private Store(Context context) {
        super(context, "readings.db", null, 1);
        prefs = context.getSharedPreferences("motorpool", Context.MODE_PRIVATE);
    }

    @Override public void onCreate(SQLiteDatabase db) { db.execSQL("create table waiting (id integer primary key autoincrement, body text not null)"); }
    @Override public void onUpgrade(SQLiteDatabase db, int from, int to) { }

    // ---------- Addresses ----------

    Address site() { return read("site"); }
    void site(Address a) { prefs.edit().putString("site", a.origin).apply(); }

    Address device() { return read("device"); }
    /** Readings for another vehicle must not go to this one. */
    synchronized void device(Address a) {
        String link = a.origin + "/track#" + a.deviceId + "." + a.deviceKey;
        Address before = device();
        if (before == null || !before.origin.equals(a.origin) || !before.deviceId.equals(a.deviceId)) {
            getWritableDatabase().delete("waiting", null, null);
            prefs.edit().remove("last").remove("vehicle").remove("plate").remove("notice").remove("version").remove("driver").apply();
        }
        prefs.edit().putString("device", link).apply();
    }

    private Address read(String name) {
        String saved = prefs.getString(name, null);
        try {
            return saved == null ? null : Address.parse(saved);
        } catch (Address.Refused e) {
            return null;
        }
    }

    String vehicle() { return prefs.getString("vehicle", null); }
    String plate() { return prefs.getString("plate", ""); }
    void vehicle(String name, String plate) { prefs.edit().putString("vehicle", name).putString("plate", plate).apply(); }

    /** What the driver still has to accept, or null. An address that was never reached counts as not accepted. */
    String notice() { return prefs.getString("notice", null); }
    String noticeVersion() { return prefs.getString("version", ""); }
    String driver() { return prefs.getString("driver", null); }
    void notice(String text, String version, String driver) { prefs.edit().putString("notice", text).putString("version", version).putString("driver", driver).apply(); }

    // ---------- Trip ----------

    boolean active() { return prefs.getBoolean("active", false); }
    void active(boolean on) { prefs.edit().putBoolean("active", on).commit(); }

    Reading last() {
        String saved = prefs.getString("last", null);
        return saved == null ? null : Reading.from(saved);
    }

    synchronized void keep(Reading r) {
        ContentValues row = new ContentValues();
        row.put("body", r.json());
        SQLiteDatabase db = getWritableDatabase();
        long id = db.insertOrThrow("waiting", null, row);
        db.delete("waiting", "id <= ?", new String[] {String.valueOf(id - MAX_WAITING)});
        if (!r.mock) prefs.edit().putString("last", r.json()).apply();
    }

    synchronized Waiting next() {
        try (Cursor c = getReadableDatabase().rawQuery("select id, body from waiting order by id limit 1", null)) {
            return c.moveToFirst() ? new Waiting(c.getLong(0), c.getString(1)) : null;
        }
    }

    synchronized void sent(Waiting w) { getWritableDatabase().delete("waiting", "id = ?", new String[] {String.valueOf(w.id)}); }

    synchronized int waiting() {
        try (Cursor c = getReadableDatabase().rawQuery("select count(*) from waiting", null)) {
            c.moveToFirst();
            return c.getInt(0);
        }
    }
}
