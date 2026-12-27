"""Reads vehicles, drivers, fuel bills and people from a spreadsheet. Either every row is good and all are saved, or none are."""

import csv
import io
import zipfile
from datetime import date, datetime

from fastapi import HTTPException
from openpyxl import load_workbook
from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import schemas as sc
from .access import sees_driver, sees_vehicle
from .config import get_settings
from .db import utcnow
from .genuine import bill_problem, plate_number
from .models import Branch, Driver, FuelBill, User, Vehicle
from .security import no_password

MAX_ROWS = 2000
ROLES = {"administrator": "admin", "admin": "admin", "manager": "manager", "viewer": "viewer"}
MAX_BYTES = 2_000_000
MAX_UNPACKED = 40_000_000
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d %b %Y", "%d-%b-%Y")
TRUE, FALSE = {"yes", "y", "true", "1"}, {"no", "n", "false", "0"}

# column -> example, which also becomes the template
TEMPLATES = {
    "vehicles": {
        "name": "Delivery 4", "plate": "KA 01 AB 1234", "make": "Tata", "model": "Ace Gold", "year": "2023", "fuel_type": "diesel", "odometer_km": "42000", "speed_limit_kmh": "80",
        "service_interval_km": "10000", "insurance_expiry": "31-03-2027", "vin": "MA1AB2CD3EF456789", "tracker_imei": "", "driver": "", "branch": "",
    },
    "drivers": {"name": "Asha Rao", "phone": "+91 98765 43210", "license_no": "KA0120200001234", "license_expiry": "15-08-2030", "branch": ""},
    "users": {"name": "Asha Rao", "email": "asha@example.com", "role": "manager", "branch": "", "phone": "+91 98765 43210"},
    "fuel": {"plate": "KA 01 AB 1234", "date": "05-12-2026", "quantity": "38.5", "amount": "3465", "odometer_km": "42350", "full_tank": "yes", "station": "Example Fuels", "bill_no": "A-1021"},
}
REQUIRED = {"vehicles": ("name", "plate", "make", "model", "year", "fuel_type"), "drivers": ("name",), "users": ("name", "email", "role"), "fuel": ("plate", "date", "quantity", "amount", "odometer_km", "station", "bill_no")}


def template(kind: str) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(TEMPLATES[kind])
    writer.writerow(TEMPLATES[kind].values())
    return "\ufeff" + out.getvalue()


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, float) and value.is_integer():  # Excel stores whole numbers, such as an IMEI, as 1.0
        return str(int(value))
    return str(value).strip()


def read_table(content: bytes) -> list[tuple[int, dict[str, str]]]:
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "The file is larger than 2 MB")
    try:
        if content[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(content)) as z:
                if sum(f.file_size for f in z.infolist()) > MAX_UNPACKED:
                    raise HTTPException(413, "The spreadsheet is too large")
            sheet = load_workbook(io.BytesIO(content), read_only=True, data_only=True).worksheets[0]
            rows = [[_cell(c) for c in r] for r in sheet.iter_rows(max_row=MAX_ROWS + 50, max_col=40, values_only=True)]
        else:
            try:
                text = content.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = content.decode("cp1252")
            first = text.split("\n", 1)[0]
            rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=";" if first.count(";") > first.count(",") else ",")]
    except HTTPException:
        raise
    except Exception as e:  # damaged or unexpected files fail in many ways
        raise HTTPException(422, "This file could not be read. Use an Excel .xlsx or a CSV file.") from e
    if not rows:
        raise HTTPException(422, "The file is empty")
    header = [h.lower().replace(" ", "_") for h in rows[0]]
    table = [(n, dict(zip(header, r))) for n, r in enumerate(rows[1:], 2) if any(r)]
    if not table:
        raise HTTPException(422, "There are no rows under the headings")
    if len(table) > MAX_ROWS:
        raise HTTPException(422, f"Import at most {MAX_ROWS} rows at a time")
    return table


def _date(value: str) -> date | None:
    if not value:
        return None
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(value, f).date()
        except ValueError:
            continue
    raise ValueError(f"'{value}' is not a date. Write it like 31-03-2027")


def _yes(value: str, default: bool) -> bool:
    if not value:
        return default
    if value.lower() in TRUE | FALSE:
        return value.lower() in TRUE
    raise ValueError(f"'{value}' should be yes or no")


def _lookup(what: str, table: dict, value: str):
    if not value:
        return None
    if value.lower() not in table:
        raise ValueError(f"No approved driver called '{value}'" if what == "driver" else f"No {what} called '{value}'")
    if table[value.lower()] is None:
        raise ValueError(f"More than one {what} is called '{value}'")
    return table[value.lower()]


def _by_name(pairs) -> dict[str, int | None]:
    out: dict[str, int | None] = {}
    for id_, name in pairs:
        out[name.lower()] = None if name.lower() in out else id_
    return out


def _explain(e: Exception) -> str:
    if isinstance(e, ValidationError):
        return ". ".join(x["msg"].removeprefix("Value error, ").capitalize() if x["type"] == "value_error" else f"{str(x['loc'][-1] if x['loc'] else 'row').replace('_', ' ')}: {x['msg']}" for x in e.errors())
    return str(e)


def parse(db: Session, user: User, kind: str, content: bytes) -> tuple[list, list[dict]]:
    """Returns the records that could be made, and what is wrong with the rest."""
    table = read_table(content)
    missing = [c for c in REQUIRED[kind] if c not in table[0][1]]
    if missing:
        raise HTTPException(422, f"These columns are missing: {', '.join(missing)}. Start from the template.")
    unknown = [c for c in table[0][1] if c and c not in TEMPLATES[kind]]
    if unknown:
        raise HTTPException(422, f"These columns are not known: {', '.join(unknown)}. Start from the template.")

    branches = _by_name(db.execute(select(Branch.id, Branch.name)))
    drivers = _by_name(db.execute(select(Driver.id, Driver.name).where(Driver.active, Driver.approved_at.is_not(None), or_(Driver.license_expiry.is_(None), Driver.license_expiry >= utcnow().date()), sees_driver(user)))) if kind == "vehicles" else {}
    fleet = {v.plate: v for v in db.scalars(select(Vehicle).where(sees_vehicle(user)))} if kind == "fuel" else {}
    bills: dict[int, list] = {}  # what is saved, and the rows above
    if kind == "fuel":
        for b in db.scalars(select(FuelBill).where(FuelBill.vehicle_id.in_([v.id for v in fleet.values()]))):
            bills.setdefault(b.vehicle_id, []).append(b)
    today = utcnow().astimezone(get_settings().tz).date()
    # Uniqueness is across the whole company, not just what this person can see.
    taken = {
        "vehicles": lambda: {"plate": set(db.scalars(select(Vehicle.plate))), "vin": set(db.scalars(select(Vehicle.vin))), "tracker_uid": set(db.scalars(select(Vehicle.tracker_uid)))},
        "drivers": lambda: {"license_no": set(db.scalars(select(Driver.license_no)))}, "users": lambda: {"email": set(db.scalars(select(User.email)))}, "fuel": dict,
    }[kind]()
    taken = {k: {str(v).upper() for v in values if v} for k, values in taken.items()}

    good, bad = [], []
    for line, row in table:
        try:
            get = lambda k: row.get(k, "")  # noqa: E731, B023
            if kind == "fuel":
                vehicle = fleet.get(get("plate").upper()) or fleet.get(plate_number(get("plate")))
                if vehicle is None:
                    raise ValueError(f"No vehicle has the plate '{get('plate')}'")
                if not vehicle.approved:
                    raise ValueError(f"{vehicle.name} must be approved before it can have fuel bills")
                record = sc.FuelIn(
                    vehicle_id=vehicle.id, filled_on=_date(get("date")), quantity=get("quantity"), amount=get("amount"), odometer_km=get("odometer_km"),
                    full_tank=_yes(get("full_tank"), True), station=get("station"), bill_no=get("bill_no"),
                )
                seen = bills.setdefault(vehicle.id, [])
                if problem := bill_problem(record, seen, vehicle.fuel_type, vehicle.year, vehicle.tank_capacity, today):
                    raise ValueError(problem)
                seen.append(record)
            else:
                branch = user.branch_id if user.branch_id is not None else _lookup("branch", branches, get("branch"))
                if kind == "users":
                    role = ROLES.get(get("role").lower())
                    if role is None:
                        raise ValueError(f"'{get('role')}' should be administrator, manager or viewer")
                    if role == "admin" and branch is not None:
                        raise ValueError("Administrators always see the whole fleet, so leave the branch empty")
                    record = sc.UserImport(name=get("name"), email=get("email"), role=role, branch_id=branch, phone=get("phone") or None)
                elif kind == "drivers":
                    record = sc.DriverIn(name=get("name"), phone=get("phone"), license_no=get("license_no"), license_expiry=_date(get("license_expiry")), branch_id=branch)
                else:
                    extra = {k: get(k) for k in ("odometer_km", "speed_limit_kmh", "service_interval_km") if get(k)}
                    record = sc.VehicleCreate(
                        name=get("name"), plate=get("plate"), make=get("make"), model=get("model"), year=get("year"), fuel_type=get("fuel_type").lower(), vin=get("vin"),
                        insurance_expiry=_date(get("insurance_expiry")), tracker_uid=get("tracker_imei"), driver_id=_lookup("driver", drivers, get("driver")), branch_id=branch, **extra,
                    )
            for field, used in taken.items():
                value = getattr(record, field)
                if value and value.upper() in used:
                    raise ValueError(f"{field.replace('_', ' ')} {value} is already in use")
            for field, used in taken.items():
                if getattr(record, field):
                    used.add(getattr(record, field).upper())
            good.append(record)
        except (ValueError, ValidationError) as e:
            bad.append({"row": line, "problem": _explain(e)})
    return good, bad


def save(db: Session, user: User, kind: str, records: list) -> list:
    from .api.vehicles import new_vehicle  # here to avoid a circular import

    make = {
        "vehicles": new_vehicle, "drivers": lambda r: Driver(**r.model_dump()), "fuel": lambda r: FuelBill(**r.model_dump()),
        "users": lambda r: User(**r.model_dump(), password_hash=no_password()),
    }[kind]
    rows = [make(r) for r in records]
    if kind != "users":
        for row in rows:
            row.created_by_id = user.id
    db.add_all(rows)
    return rows
