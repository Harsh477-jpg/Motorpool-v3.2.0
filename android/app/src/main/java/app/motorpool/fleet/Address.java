package app.motorpool.fleet;

import java.net.URI;
import java.net.URISyntaxException;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** The address of a Motorpool site, with a vehicle's key when it came from a driver's link. */
final class Address {
    enum Problem { EMPTY, NOT_AN_ADDRESS, NOT_ENCRYPTED, BAD_LINK }

    static final class Refused extends Exception {
        final Problem problem;
        Refused(Problem problem) { super(problem.name()); this.problem = problem; }
    }

    private static final Pattern KEY = Pattern.compile("([\\w-]{1,40})\\.([0-9a-f]{64})");
    private static final Pattern HOST = Pattern.compile("[a-z0-9]([a-z0-9.-]*[a-z0-9])?");
    private static final Pattern PRIVATE = Pattern.compile("localhost|10(\\.\\d{1,3}){3}|192\\.168(\\.\\d{1,3}){2}|172\\.(1[6-9]|2\\d|3[01])(\\.\\d{1,3}){2}|127(\\.\\d{1,3}){3}");

    final String origin, host, deviceId, deviceKey;

    private Address(String origin, String host, String deviceId, String deviceKey) {
        this.origin = origin;
        this.host = host;
        this.deviceId = deviceId;
        this.deviceKey = deviceKey;
    }

    boolean hasDevice() { return deviceKey != null; }
    boolean encrypted() { return origin.startsWith("https://"); }

    /** Takes what a person types or pastes: a bare name, a full address, or a driver's link. */
    static Address parse(String text) throws Refused {
        String typed = text == null ? "" : text.trim();
        if (typed.isEmpty()) throw new Refused(Problem.EMPTY);
        boolean bare = !typed.contains("://");
        URI uri;
        try {
            uri = new URI(bare ? "https://" + typed : typed);
        } catch (URISyntaxException e) {
            throw new Refused(Problem.NOT_AN_ADDRESS);
        }
        String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase(Locale.ROOT);
        String scheme = uri.getScheme().toLowerCase(Locale.ROOT);
        boolean local = PRIVATE.matcher(host).matches();
        if (!HOST.matcher(host).matches() || !(local || host.contains(".")) || uri.getUserInfo() != null || uri.getPort() > 65535) throw new Refused(Problem.NOT_AN_ADDRESS);
        if (bare && local) scheme = "http"; // office computers rarely have a certificate
        if (!scheme.equals("https") && !scheme.equals("http")) throw new Refused(Problem.NOT_AN_ADDRESS);
        if (scheme.equals("http") && !local) throw new Refused(Problem.NOT_ENCRYPTED);
        int port = uri.getPort();
        String origin = scheme + "://" + host + (port < 0 || port == (scheme.equals("https") ? 443 : 80) ? "" : ":" + port);

        if (!"/track".equals(uri.getPath())) return new Address(origin, host, null, null);
        Matcher key = KEY.matcher(uri.getFragment() == null ? "" : uri.getFragment());
        if (!key.matches()) throw new Refused(Problem.BAD_LINK);
        return new Address(origin, host, key.group(1), key.group(2));
    }

    /** From the button on the driver's page. */
    static Address link(String server, String id, String key) throws Refused {
        return parse(parse(server).origin + "/track#" + id + "." + key);
    }

    /** Whether a page belongs to this site. Anything else opens in the browser. */
    boolean owns(String url) {
        try {
            return parse(url.split("[?#]", 2)[0].replaceFirst("(://[^/]+).*", "$1")).origin.equals(origin);
        } catch (Refused e) {
            return false;
        }
    }
}
