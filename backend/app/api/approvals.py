"""New records count only after someone compares them with the paper: the registration certificate, the driving licence
or the fuel bill. People who signed up wait here too, for an administrator."""

import hashlib

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from .. import audit, genuine, notify
from .. import schemas as sc
from ..access import found, sees_driver, sees_vehicle
from ..config import get_settings
from ..db import get_db, utcnow
from ..features import everything
from ..models import Driver, FuelBill, Proof, User, Vehicle
from ..security import admin, manager
from .users import check_branch

router = APIRouter()
MAX_FILES = 4
# What the paper shows. Changing any of these sends the record back for approval.
KINDS = {
    "vehicle": (Vehicle, ("plate", "vin", "make", "model", "year", "fuel_type"), Proof.vehicle_id, "registration certificate"),
    "driver": (Driver, ("name", "license_no", "license_expiry"), Proof.driver_id, "driving licence"),
    "fuel": (FuelBill, ("vehicle_id", "filled_on", "quantity", "amount", "odometer_km", "bill_no", "station"), Proof.fuel_bill_id, "fuel bill"),
}


def kind_of(row) -> str:
    return next(k for k, (model, *_) in KINDS.items() if isinstance(row, model))


def entered(row, user: User) -> None:
    row.created_by_id, row.approved_at, row.approved_by_id = user.id, None, None


def change(row, fields: dict, user: User) -> None:
    """Saves new values. What the approver compared must stay as it was, or the record waits again."""
    watched = KINDS[kind_of(row)][1]
    if any(k in fields and fields[k] != getattr(row, k) for k in watched):
        entered(row, user)
    for k, v in fields.items():
        setattr(row, k, v)


def _find(db: Session, user: User, kind: str, id_: int, lock: bool = False):
    if kind not in KINDS:
        raise HTTPException(404, "Not found")
    model = KINDS[kind][0]
    query = select(model).where(model.id == id_)
    if kind == "fuel":
        query = query.join(Vehicle, Vehicle.id == FuelBill.vehicle_id)
    query = query.where(sees_driver(user) if kind == "driver" else sees_vehicle(user))
    return found(db.scalar(query.with_for_update(of=model) if lock else query), "Record")


def _proofs(db: Session, kind: str, ids) -> dict[int, list[Proof]]:
    column = KINDS[kind][2]
    out: dict[int, list[Proof]] = {}
    for p in db.scalars(select(Proof).where(column.in_(ids)).order_by(Proof.id)):
        out.setdefault(getattr(p, column.key), []).append(p)
    return out


def _seen(kind: str, row, proofs: list[Proof]) -> str:
    values = [repr(getattr(row, k)) for k in KINDS[kind][1]] + [p.sha256 for p in proofs]
    return hashlib.sha256("|".join(values).encode()).hexdigest()


def _missing(kind: str, row, proofs: list[Proof]) -> list[str]:
    out = []
    if kind == "vehicle" and not row.vin:
        out.append("the chassis number (VIN)")
    if kind == "driver":
        out += [what for what, there in (("the licence number", row.license_no), ("the phone number", row.phone), ("the date the licence is valid until", row.license_expiry)) if not there]
        if row.license_expiry and row.license_expiry < _today():
            out.append("a licence that has not expired")
    if kind == "fuel":
        out += [what for what, there in (("the bill number", row.bill_no), ("the station", row.station)) if not there]
        if not row.vehicle.approved:
            out.append("approval of the vehicle")
    # Older entries were saved before these checks existed.
    checks = {"vehicle": (("plate", genuine.plate_number), ("vin", genuine.chassis_number)), "driver": (("license_no", genuine.licence_number), ("phone", genuine.phone_number)), "fuel": ()}[kind]
    for field, check in checks:
        try:
            if getattr(row, field):
                check(getattr(row, field))
        except ValueError:
            out.append({"plate": "a correct number plate", "vin": "a correct chassis number", "license_no": "a correct licence number", "phone": "a correct phone number"}[field])
    if not proofs:
        out.append(f"a photo or PDF of the {KINDS[kind][3]}")
    return out


def _today():
    return utcnow().astimezone(get_settings().tz).date()


def _own(user: User, row, proofs: list[Proof]) -> bool:
    return row.created_by_id == user.id or any(p.uploaded_by_id == user.id for p in proofs)


def _proof_out(p: Proof) -> dict:
    return {"id": p.id, "mime": p.mime, "size": p.size, "uploaded_at": p.uploaded_at}


def _facts(kind: str, row) -> list[list[str]]:
    show = lambda v: "Not given" if v in (None, "") else str(v)  # noqa: E731
    if kind == "vehicle":
        return [["Plate", row.plate], ["Chassis number", show(row.vin)], ["Make and model", f"{row.make} {row.model}"], ["Year", show(row.year)], ["Fuel", "CNG" if row.fuel_type == "cng" else row.fuel_type.capitalize()]]
    if kind == "driver":
        return [["Licence number", show(row.license_no)], ["Valid until", f"{row.license_expiry:%d %b %Y}" if row.license_expiry else "Not given"], ["Phone", show(row.phone)]]
    return [["Bill number", show(row.bill_no)], ["Station", show(row.station)], ["Date", f"{row.filled_on:%d %b %Y}"], ["Quantity", f"{row.quantity:g}"], ["Amount", f"₹{row.amount:,.2f}"], ["Odometer", f"{row.odometer_km:,.0f} km"]]


def _pending(kind: str, user: User):
    if kind == "vehicle":
        return select(Vehicle).where(Vehicle.approved_at.is_(None), Vehicle.status != "retired", sees_vehicle(user))
    if kind == "driver":
        return select(Driver).where(Driver.approved_at.is_(None), Driver.active, sees_driver(user))
    return select(FuelBill).join(Vehicle, Vehicle.id == FuelBill.vehicle_id).options(joinedload(FuelBill.vehicle)).where(FuelBill.approved_at.is_(None), sees_vehicle(user))


def _kinds(db: Session) -> list[str]:
    """Fuel bills wait out of sight while the launch version leaves fuel out."""
    return [k for k in KINDS if k != "fuel" or everything(db)]


def _signups():
    return select(User).where(User.approved.is_(False), User.email_verified_at.is_not(None), User.active)


def waiting_count(db: Session, user: User) -> int:
    if user.role == "viewer":
        return 0
    queries = [_pending(k, user) for k in _kinds(db)] + ([_signups()] if user.role == "admin" else [])
    return sum(db.scalar(select(func.count()).select_from(q.options().subquery())) or 0 for q in queries)


@router.get("/approvals")
def approvals(user: User = Depends(manager), db: Session = Depends(get_db)):
    records = []
    names = dict(db.execute(select(User.id, User.name)).all())
    for kind in _kinds(db):
        rows = db.scalars(_pending(kind, user).order_by(KINDS[kind][0].id).limit(100)).all()
        proofs = _proofs(db, kind, [r.id for r in rows])
        for r in rows:
            files = proofs.get(r.id, [])
            records.append({
                "kind": kind, "id": r.id, "name": r.vehicle.name if kind == "fuel" else r.name, "facts": _facts(kind, r), "proofs": [_proof_out(p) for p in files], "missing": _missing(kind, r, files),
                "entered_by": names.get(r.created_by_id), "own": _own(user, r, files), "seen": _seen(kind, r, files), "paper": KINDS[kind][3],
            })
    people = [{"id": p.id, "name": p.name, "email": p.email, "created_at": p.created_at} for p in db.scalars(_signups().order_by(User.id).limit(100))] if user.role == "admin" else []
    return {"people": people, "records": records}


@router.post("/approvals/{kind}/{id_}", status_code=204)
def approve(kind: str, id_: int, body: sc.ApproveIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    row = _find(db, user, kind, id_, lock=True)
    proofs = _proofs(db, kind, [id_]).get(id_, [])
    if row.approved:
        raise HTTPException(409, "Someone has already approved this")
    if missing := _missing(kind, row, proofs):
        raise HTTPException(409, f"Still needed: {', '.join(missing)}")
    if body.seen != _seen(kind, row, proofs):
        raise HTTPException(409, "This record changed since you opened it. Look at it again.")
    own = _own(user, row, proofs)
    if own and user.role != "admin":
        raise HTTPException(403, "Someone else must approve what you entered yourself")
    row.approved_at, row.approved_by_id = utcnow(), user.id
    audit.record(db, user, "approved", audit.KINDS[type(row)], audit.name_of(db, row), "entered by the same person" if own else "")
    db.commit()


# ---------- People who signed up ----------


@router.post("/users/{user_id}/approve", response_model=sc.UserOut)
def approve_person(user_id: int, body: sc.ApproveUserIn, me: User = Depends(admin), db: Session = Depends(get_db)):
    person = found(db.scalar(select(User).where(User.id == user_id).with_for_update()), "User")
    if person.approved:
        raise HTTPException(409, "They already have access")
    if person.email_verified_at is None:
        raise HTTPException(409, "They have not confirmed their email address yet")
    check_branch(db, body.role, body.branch_id)
    person.role, person.branch_id, person.approved = body.role, body.branch_id, True
    s = get_settings()
    notify.queue(db, person, "email", "Your Motorpool account is ready", f"Hello {person.name},\n\nYou can now sign in to Motorpool with {person.email}." + (f"\n\n{s.public_url.rstrip('/')}" if s.public_url else ""))
    db.commit()
    return person


@router.delete("/users/{user_id}", status_code=204)
def refuse_person(user_id: int, _: User = Depends(admin), db: Session = Depends(get_db)):
    """Only for sign-ups. People who had access are switched off instead, so that the history keeps their name."""
    person = found(db.scalar(select(User).where(User.id == user_id).with_for_update()), "User")
    if person.approved:
        raise HTTPException(409, "Remove their access instead")
    db.delete(person)
    db.commit()


# ---------- Photos and PDFs ----------


@router.get("/{kind}/{id_}/proofs")
def list_proofs(kind: str, id_: int, user: User = Depends(manager), db: Session = Depends(get_db)):
    _find(db, user, kind, id_)
    return [_proof_out(p) for p in _proofs(db, kind, [id_]).get(id_, [])]


@router.post("/{kind}/{id_}/proofs", status_code=201)
async def add_proof(kind: str, id_: int, request: Request, user: User = Depends(manager), db: Session = Depends(get_db)):
    """The body is the file itself."""
    content = b""
    async for chunk in request.stream():
        content += chunk
        if len(content) > genuine.MAX_PROOF:
            raise HTTPException(413, "The file is larger than 5 MB")
    return await run_in_threadpool(_save_proof, db, user, kind, id_, content)


def _save_proof(db: Session, user: User, kind: str, id_: int, content: bytes) -> dict:
    row = _find(db, user, kind, id_, lock=True)
    mime = genuine.file_type(content)
    if mime is None:
        raise HTTPException(422, "Use a photo (JPEG, PNG or WebP) or a PDF")
    column = KINDS[kind][2].key
    if len(_proofs(db, kind, [id_]).get(id_, [])) >= MAX_FILES:
        raise HTTPException(409, f"There are already {MAX_FILES} files. Delete one first.")
    digest = hashlib.sha256(content).hexdigest()
    if db.scalar(select(Proof.id).where(Proof.sha256 == digest)):
        raise HTTPException(409, "This very file was already used, here or for another record. Each record needs its own photo.")
    proof = Proof(**{column: id_}, mime=mime, size=len(content), sha256=digest, data=content, uploaded_by_id=user.id)
    db.add(proof)
    audit.record(db, user, "added", "photo or PDF", audit.name_of(db, row))
    db.commit()
    return _proof_out(proof)


def _proof(db: Session, user: User, proof_id: int):
    p = found(db.get(Proof, proof_id), "File")
    kind, id_ = next((k, getattr(p, c.key)) for k, (_, _, c, _) in KINDS.items() if getattr(p, c.key))
    return p, _find(db, user, kind, id_)


@router.get("/proofs/{proof_id}")
def show_proof(proof_id: int, user: User = Depends(manager), db: Session = Depends(get_db)):
    p, _ = _proof(db, user, proof_id)
    # A PDF is downloaded rather than shown, because it can hold scripts.
    where = "attachment" if p.mime == "application/pdf" else "inline"
    end = p.mime.split("/")[1]
    return Response(p.data, media_type=p.mime, headers={"Content-Disposition": f'{where}; filename="proof-{p.id}.{end}"', "Content-Security-Policy": "default-src 'none'; sandbox"})


@router.delete("/proofs/{proof_id}", status_code=204)
def delete_proof(proof_id: int, user: User = Depends(manager), db: Session = Depends(get_db)):
    p, row = _proof(db, user, proof_id)
    if row.approved and user.role != "admin":
        raise HTTPException(409, "This file was used for the approval, so only an administrator can delete it")
    audit.record(db, user, "deleted", "photo or PDF", audit.name_of(db, row))
    if row.approved:
        entered(row, user)
    db.delete(p)
    db.commit()
