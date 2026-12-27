"""What counts as a believable detail. Software can tell that a number is possible, not that it is true, so a person
compares each record with its paper as well. See api/approvals.py."""

import re
from datetime import date, timedelta

import dns.exception
import dns.resolver
from disposable_email_domains import blocklist
from email_validator import EmailNotValidError, EmailUndeliverableError, validate_email

from .config import get_settings

# ---------- People ----------

COMMON = ("password", "passw0rd", "p@ssw0rd", "motorpool", "qwerty", "asdfgh", "welcome", "letmein", "admin", "iloveyou", "india", "abc123", "changeme")


def email_address(value: str) -> str:
    """Tidies an address and refuses throwaway ones. Whether it exists is only known once its owner uses the code sent there."""
    try:
        found = validate_email(value.strip(), check_deliverability=False)
    except EmailNotValidError as e:
        raise ValueError(str(e)) from e
    domain = found.ascii_domain.lower()
    parts = domain.split(".")
    if any(".".join(parts[i:]) in blocklist for i in range(len(parts) - 1)):
        raise ValueError("this is a throwaway mail service. Use your work or personal address")
    return found.normalized.lower()


def accepts_mail(address: str) -> bool:
    """False only when the domain surely takes no mail. When looking it up fails, the code sent there decides."""
    if get_settings().demo_data:  # its inbox catches everything, so any address will do
        return True
    # Some office networks answer "no such name" for everything outside. Then this check knows nothing.
    return _has_mail_server(address) or not _has_mail_server("someone@gmail.com")


def _has_mail_server(address: str) -> bool:
    try:
        resolver = dns.resolver.Resolver()
        resolver.lifetime = 4
        validate_email(address, check_deliverability=True, dns_resolver=resolver)
    except EmailUndeliverableError:
        return False
    except (EmailNotValidError, dns.exception.DNSException):
        pass
    return True


def allowed_domain(address: str) -> bool:
    allowed = {d.strip().lower().lstrip("@") for d in get_settings().allowed_email_domains.split(",") if d.strip()}
    return not allowed or address.rsplit("@", 1)[-1] in allowed


def strong_password(value: str) -> str:
    missing = [what for pattern, what in ((r"[a-z]", "a small letter"), (r"[A-Z]", "a capital letter"), (r"\d", "a number"), (r"[^A-Za-z0-9\s]", "a symbol such as ! or #")) if not re.search(pattern, value)]
    if len(value) < 12:
        missing.insert(0, "at least 12 characters")
    if missing:
        raise ValueError(f"the password still needs {', '.join(missing)}")
    plain = value.lower()
    if any(word in plain for word in COMMON) or re.search(r"(.)\1{3}", plain) or _run(plain):
        raise ValueError("this password is easy to guess. Leave out common words, repeats and runs such as 12345")
    return value


def _run(text: str) -> bool:
    """Five characters that each follow the last, such as 12345 or edcba."""
    steps = [ord(b) - ord(a) for a, b in zip(text, text[1:])]
    return any(steps[i:i + 4] in ([1] * 4, [-1] * 4) for i in range(len(steps) - 3))


def not_about(password: str, name: str, email: str) -> None:
    """A password must not hold its owner's name or address, which anyone would try first."""
    words = re.split(r"[^a-z0-9]+", f"{name} {email.split('@')[0]}".lower())
    if any(len(w) >= 4 and w in password.lower() for w in words):
        raise ValueError("the password must not contain your name or email address")


def phone_number(value: str | None) -> str | None:
    """Ten digits are taken as Indian."""
    v = re.sub(r"[\s()-]", "", value or "")
    if re.fullmatch(r"0?[6-9]\d{9}", v):
        v = "+91" + v[-10:]
    if v and (not re.fullmatch(r"\+[1-9]\d{7,14}", v) or v.startswith("+91") and not re.fullmatch(r"\+91[6-9]\d{9}", v)):
        raise ValueError("write a real phone number with its country code, such as +91 98765 43210")
    return v or None


# ---------- Vehicles and drivers ----------

STATES = "AN AP AR AS BR CG CH DD DL DN GA GJ HP HR JH JK KA KL LA LD MH ML MN MP MZ NL OD OR PB PY RJ SK TG TN TR TS UA UK UP WB".split()


def plate_number(value: str) -> str:
    """One way to write each plate, so that KA01AB1234 and KA 01 AB 1234 cannot both be added."""
    v = re.sub(r"[^A-Z0-9]", "", value.upper())
    if (m := re.fullmatch(r"([A-Z]{2})(\d{1,2})([A-Z]{0,3})(\d{1,4})", v)) and m[1] in STATES and int(m[4]):
        district = m[2].lstrip("0") if m[1] == "DL" else m[2].zfill(2)
        return " ".join(x for x in (m[1], district, m[3], m[4].zfill(4)) if x)
    if m := re.fullmatch(r"(\d{2})BH(\d{4})([A-Z]{1,2})", v):
        return f"{m[1]} BH {m[2]} {m[3]}"
    if (m := re.fullmatch(r"T(\d{4})([A-Z]{2})(\d{1,4})([A-Z]{0,2})", v)) and m[2] in STATES:  # temporary, for a new vehicle
        return " ".join(x for x in (f"T{m[1]}", m[2], m[3].zfill(4), m[4]) if x)
    raise ValueError("this is not an Indian number plate. Write it like KA 01 AB 1234 or 22 BH 1234 AA")


def chassis_number(value: str | None) -> str | None:
    v = re.sub(r"[\s-]", "", (value or "").upper())
    if v and not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", v):
        raise ValueError("a chassis number (VIN) has 17 letters and digits, and never I, O or Q. Copy it from the registration certificate")
    if v and len(set(v)) < 5:
        raise ValueError("this is not a real chassis number")
    return v or None


def licence_number(value: str | None) -> str | None:
    """State, office, year of issue and seven digits: KA01 2020 0001234."""
    v = re.sub(r"[^A-Z0-9]", "", (value or "").upper())
    if not v:
        return None
    if get_settings().demo_data and re.fullmatch(r"KADEMO\d+", v):
        return f"KA-DEMO-{v[6:]}"
    m = re.fullmatch(r"([A-Z]{2})(\d{2})((?:19|20)\d{2})(\d{7})", v)
    if not m or m[1] not in STATES or int(m[3]) > date.today().year or not int(m[4]):
        raise ValueError("this is not an Indian driving licence number. It has 15 characters, such as KA01 2020 0001234")
    return v


# ---------- Fuel bills ----------

# Rupees for one litre, kg or kWh. Wide on purpose: this catches a slipped digit, not an expensive station.
PRICES = {"petrol": (60, 200), "diesel": (60, 200), "cng": (40, 200), "electric": (3, 60)}


def bill_problem(bill, others, fuel_type: str, vehicle_year: int, tank: float | None, today: date) -> str | None:
    """Compares a bill with the vehicle and its other bills. Returns what is wrong, or None."""
    if bill.filled_on > today:
        return "The date is in the future"
    if bill.filled_on.year < vehicle_year - 1:
        return "The date is before the vehicle was built"
    low, high = PRICES[fuel_type]
    price = bill.amount / bill.quantity
    if not low <= price <= high:
        return f"That makes ₹{price:.2f} for each unit, which cannot be right. Check the quantity and the amount"
    if tank and bill.quantity > tank * 1.05:
        return f"The tank holds {tank:g}, so {bill.quantity:g} does not fit"
    for o in others:
        if bill.bill_no and o.bill_no and _same(bill.bill_no, o.bill_no) and (o.filled_on == bill.filled_on or _same(bill.station, o.station)):
            return f"Bill {bill.bill_no} was already entered, for {o.filled_on:%d %b %Y}"
        if (o.filled_on, o.quantity, o.amount) == (bill.filled_on, bill.quantity, bill.amount):
            return "A bill with the same date, quantity and amount was already entered"
        if o.filled_on < bill.filled_on and o.odometer_km > bill.odometer_km:
            return f"The odometer was already at {o.odometer_km:.0f} km on {o.filled_on:%d %b %Y}"
        if o.filled_on > bill.filled_on and o.odometer_km < bill.odometer_km:
            return f"The odometer was only at {o.odometer_km:.0f} km later, on {o.filled_on:%d %b %Y}"
    # More than a vehicle can drive in the days between two bills
    before = max((o for o in others if o.filled_on <= bill.filled_on and o.odometer_km <= bill.odometer_km), key=lambda o: o.odometer_km, default=None)
    if before:
        days = max(1, (bill.filled_on - before.filled_on) / timedelta(days=1) + 1)
        if (bill.odometer_km - before.odometer_km) / days > 1500:
            return f"That is {bill.odometer_km - before.odometer_km:.0f} km in {days:.0f} days. Check the odometer"
    return None


def _same(a: str | None, b: str | None) -> bool:
    tidy = lambda v: re.sub(r"[^a-z0-9]", "", (v or "").lower())  # noqa: E731
    return tidy(a) == tidy(b)


# ---------- Proof ----------

MAX_PROOF = 5_000_000


def file_type(content: bytes) -> str | None:
    """Goes by what is in the file, because a name or a header can say anything."""
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    return None
