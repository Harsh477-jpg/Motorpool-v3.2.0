package app.motorpool.fleet;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/** Talks to the site for everything outside the web pages. Never call it on the main thread. */
final class Server {
    enum Sent { ALL, NO_SIGNAL, KEY_REFUSED, VEHICLE_REFUSED }

    static final class Reply {
        final int status;
        final String body;
        Reply(int status, String body) { this.status = status; this.body = body; }
        boolean ok() { return status >= 200 && status < 300; }
    }

    private static final Object SENDING = new Object();
    /** Why the server refused the vehicle, in its own words. */
    static volatile String detail;

    static Reply call(Address a, String path, String body) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(a.origin + path).openConnection();
        try {
            c.setConnectTimeout(15000);
            c.setReadTimeout(20000);
            c.setInstanceFollowRedirects(false); // the vehicle's key must not follow a redirect to another site
            if (a.hasDevice()) {
                c.setRequestProperty("X-Device-Id", a.deviceId);
                c.setRequestProperty("X-Device-Key", a.deviceKey);
                c.setRequestProperty("X-Tracker", "phone");
            }
            if (body != null) {
                byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
                c.setRequestProperty("Content-Type", "application/json");
                c.setDoOutput(true);
                c.setFixedLengthStreamingMode(bytes.length);
                c.getOutputStream().write(bytes);
            }
            int status = c.getResponseCode();
            return new Reply(status, read(status < 400 ? c.getInputStream() : c.getErrorStream()));
        } finally {
            c.disconnect();
        }
    }

    private static String read(InputStream in) throws IOException {
        if (in == null) return "";
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] part = new byte[8192];
        for (int n; (n = in.read(part)) > 0 && out.size() < 1_000_000; ) out.write(part, 0, n);
        return out.toString("UTF-8");
    }

    static boolean isMotorpool(Address a) throws IOException {
        try {
            Reply r = call(a, "/api/config", null);
            return r.ok() && new JSONObject(r.body).has("needs_first_admin");
        } catch (JSONException e) {
            return false;
        }
    }

    /** Sends what is waiting, oldest first. */
    static Sent flush(Store store) {
        synchronized (SENDING) {
            Address device = store.device();
            if (device == null) return Sent.ALL;
            try {
                for (Store.Waiting next = store.next(); next != null; next = store.next()) {
                    Reply r = call(device, "/api/device/telemetry", next.body);
                    if (r.status == 401) return Sent.KEY_REFUSED;
                    if (r.status == 403) return refused(r);
                    if (!r.ok() && r.status != 422) return Sent.NO_SIGNAL; // the server is busy or restarting, so try again later
                    store.sent(next);
                }
                return Sent.ALL;
            } catch (IOException e) {
                return Sent.NO_SIGNAL;
            }
        }
    }

    /** Learns which vehicle the key belongs to, and whether it still works. */
    static Sent identify(Store store, Address device) {
        try {
            Reply r = call(device, "/api/device", null);
            if (r.status == 401) return Sent.KEY_REFUSED;
            if (r.status == 403) return refused(r);
            if (!r.ok()) return Sent.NO_SIGNAL;
            JSONObject v = new JSONObject(r.body);
            JSONObject notice = v.optJSONObject("notice"); // sites before version 3.2 have none
            if (notice == null || notice.getBoolean("accepted")) store.notice(null, null, null);
            else store.notice(notice.getString("text"), notice.getString("version"), v.isNull("driver") ? null : v.getString("driver"));
            store.vehicle(v.getString("name"), v.getString("plate"));
            return Sent.ALL;
        } catch (IOException | JSONException e) {
            return Sent.NO_SIGNAL;
        }
    }

    /** Tells the site that the driver accepts the notice. False when it did not arrive. */
    static boolean accept(Store store, Address device) {
        try {
            Reply r = call(device, "/api/device/notice", new JSONObject().put("version", store.noticeVersion()).toString());
            return r.ok() || r.status == 409; // 409: the words changed, and identify fetches the new ones
        } catch (IOException | JSONException e) {
            return false;
        }
    }

    private static Sent refused(Reply r) {
        try {
            detail = new JSONObject(r.body).getString("detail");
        } catch (JSONException e) {
            detail = null;
        }
        return Sent.VEHICLE_REFUSED;
    }
}
