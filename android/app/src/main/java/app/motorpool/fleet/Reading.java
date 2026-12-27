package app.motorpool.fleet;

import org.json.JSONException;
import org.json.JSONObject;

import java.time.Instant;

/** One position as the server takes it. The same rules as frontend/src/tracking.ts, so both kinds of phone tracking agree. */
final class Reading {
    private static final double MAX_ERROR_M = 100; // a fix less certain than this would draw a zigzag

    final long at;
    final double lat, lng, speedKmh;
    final Double heading;
    final boolean ignition, mock;

    Reading(long at, double lat, double lng, double speedKmh, Double heading, boolean ignition, boolean mock) {
        this.at = at;
        this.lat = lat;
        this.lng = lng;
        this.speedKmh = speedKmh;
        this.heading = heading;
        this.ignition = ignition;
        this.mock = mock;
    }

    /** Null when the fix is too uncertain. Speed is in metres per second, and is worked out from the last fix when missing. */
    static Reading of(long at, double lat, double lng, double accuracy, Double speed, Double heading, boolean mock, Reading last) {
        if (accuracy > MAX_ERROR_M) return null;
        double metresPerSecond = 0;
        if (speed != null) metresPerSecond = speed;
        else if (last != null && at > last.at) {
            double moved = metres(last.lat, last.lng, lat, lng);
            if (moved > accuracy) metresPerSecond = moved / ((at - last.at) / 1000.0); // less than the error is not movement
        }
        return new Reading(at, lat, lng, Math.min(400, Math.round(metresPerSecond * 36) / 10.0), heading, true, mock);
    }

    /** Ends the trip where it was last seen. */
    Reading end(long when) {
        return new Reading(Math.max(when, at + 1), lat, lng, 0, null, false, false);
    }

    static double metres(double lat1, double lng1, double lat2, double lng2) {
        double x = Math.toRadians(lng2 - lng1) * Math.cos(Math.toRadians((lat1 + lat2) / 2)), y = Math.toRadians(lat2 - lat1);
        return Math.hypot(x, y) * 6371000;
    }

    String json() {
        try {
            JSONObject o = new JSONObject().put("ts", Instant.ofEpochMilli(at).toString()).put("lat", lat).put("lng", lng).put("speed_kmh", speedKmh).put("ignition", ignition);
            if (heading != null) o.put("heading", heading);
            if (mock) o.put("mock", true);
            return o.toString();
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
    }

    static Reading from(String json) {
        try {
            JSONObject o = new JSONObject(json);
            return new Reading(Instant.parse(o.getString("ts")).toEpochMilli(), o.getDouble("lat"), o.getDouble("lng"), o.getDouble("speed_kmh"), o.has("heading") ? o.getDouble("heading") : null, o.getBoolean("ignition"), o.optBoolean("mock"));
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
    }
}
