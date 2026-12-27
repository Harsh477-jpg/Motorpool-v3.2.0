package app.motorpool.fleet;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.json.JSONObject;
import org.junit.Test;

/** The same cases as frontend/tests/track.test.tsx. */
public class ReadingTest {
    private static final Reading BEFORE = Reading.of(0, 12.95, 77.6, 8, 0.0, null, false, null);

    @Test public void leavesOutUncertainFixes() {
        assertNull(Reading.of(0, 12.95, 77.6, 101, 5.0, null, false, null));
        assertEquals(36, Reading.of(0, 12.95, 77.6, 100, 10.0, null, false, null).speedKmh, 0);
        assertEquals(400, Reading.of(0, 12.95, 77.6, 5, 500.0, null, false, null).speedKmh, 0);
    }

    @Test public void worksOutAMissingSpeed() {
        assertEquals(0, Reading.of(5000, 12.95, 77.6, 8, null, null, false, null).speedKmh, 0);
        assertEquals(80, Reading.of(5000, 12.951, 77.6, 8, null, null, false, BEFORE).speedKmh, 1); // 111 m in 5 s
        assertEquals(0, Reading.of(5000, 12.95005, 77.6, 8, null, null, false, BEFORE).speedKmh, 0); // 5 m, within the error
    }

    @Test public void endsWhereItWasLastSeen() {
        Reading end = BEFORE.end(-50);
        assertEquals(1, end.at); // never before the last reading, or the server would drop it
        assertFalse(end.ignition);
        assertEquals(12.95, end.lat, 0);
    }

    @Test public void writesWhatTheServerReads() throws Exception {
        JSONObject o = new JSONObject(Reading.of(1767225600123L, 12.95, 77.6, 8, 10.0, 90.0, false, null).json());
        assertEquals("2026-01-01T00:00:00.123Z", o.getString("ts"));
        assertEquals(36, o.getDouble("speed_kmh"), 0);
        assertTrue(o.getBoolean("ignition") && o.getDouble("heading") == 90 && !o.has("mock"));
        Reading fake = Reading.from(Reading.of(5, 1, 2, 3, null, null, true, null).json());
        assertTrue(fake.mock && fake.heading == null && fake.at == 5);
    }
}
