package app.motorpool.fleet;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import org.junit.Test;

public class AddressTest {
    private static final String KEY = "0123456789abcdef".repeat(4);

    private static void refused(Address.Problem why, String text) {
        try {
            fail(text + " became " + Address.parse(text).origin);
        } catch (Address.Refused e) {
            assertEquals(text, why, e.problem);
        }
    }

    @Test public void takesWhatPeopleType() throws Exception {
        assertEquals("https://fleet.example.in", Address.parse(" fleet.example.in ").origin);
        assertEquals("https://fleet.example.in", Address.parse("HTTPS://Fleet.Example.in:443/vehicles?x=1").origin);
        assertEquals("https://fleet.example.in:8443", Address.parse("https://fleet.example.in:8443/").origin);
        assertEquals("http://192.168.1.5:8080", Address.parse("192.168.1.5:8080").origin);
        assertNull(Address.parse("fleet.example.in").deviceKey);
    }

    @Test public void refusesWhatIsNotSafe() {
        refused(Address.Problem.EMPTY, "  ");
        for (String bad : new String[] {"fleet", "a b.in", "ftp://fleet.example.in", "javascript:alert(1)", "https://me@fleet.example.in", "https://", "file:///data/x", "https://fleet.example.in:99999"}) refused(Address.Problem.NOT_AN_ADDRESS, bad);
        for (String open : new String[] {"http://fleet.example.in", "http://172.32.0.1", "http://192.168.1.5.example.in", "http://11.0.0.1", "http://10.example.in"}) refused(Address.Problem.NOT_ENCRYPTED, open);
    }

    @Test public void readsDriverLinks() throws Exception {
        Address a = Address.parse("https://fleet.example.in/track#MP-1a_2B." + KEY);
        assertTrue(a.hasDevice());
        assertEquals("MP-1a_2B", a.deviceId);
        assertEquals(KEY, a.deviceKey);
        assertEquals(a.deviceId, Address.link("https://fleet.example.in", "MP-1a_2B", KEY).deviceId);
        refused(Address.Problem.BAD_LINK, "https://fleet.example.in/track");
        refused(Address.Problem.BAD_LINK, "https://fleet.example.in/track#MP-1." + KEY.substring(1));
    }

    @Test public void knowsItsOwnPages() throws Exception {
        Address a = Address.parse("https://fleet.example.in");
        for (String own : new String[] {"https://fleet.example.in", "https://fleet.example.in/trips?from=a b", "https://fleet.example.in:443/track#x"}) assertTrue(own, a.owns(own));
        for (String other : new String[] {"https://fleet.example.in.evil.com/", "https://evil.com/https://fleet.example.in", "http://fleet.example.in/", "https://fleet.example.in@evil.com/", "https://parivahan.gov.in", "intent://x", "https:\\\\evil.com"}) assertFalse(other, a.owns(other));
    }
}
