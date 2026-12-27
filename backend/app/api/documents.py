from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from .. import schemas as sc
from ..access import found, get_vehicle, sees_vehicle
from ..config import get_settings
from ..db import get_db, utcnow
from ..models import Document, User, Vehicle
from ..security import current_user, manager
from ..telemetry import check_documents
router = APIRouter()


def _out(d: Document) -> dict:
    return {**{k: getattr(d, k) for k in sc.DocumentOut.model_fields if k not in ("vehicle_name", "plate")}, "vehicle_name": d.vehicle.name, "plate": d.vehicle.plate}


def _get(db: Session, user: User, document_id: int) -> Document:
    return found(db.scalar(select(Document).join(Vehicle).where(Document.id == document_id, sees_vehicle(user))), "Document")


def _save(db: Session) -> None:
    """A new date should raise or clear its alert at once."""
    now = utcnow()
    db.flush()
    check_documents(db, now.astimezone(get_settings().tz).date(), now)
    db.commit()


@router.get("/documents", response_model=list[sc.DocumentOut])
def list_documents(vehicle_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = select(Document).join(Vehicle).options(joinedload(Document.vehicle)).where(sees_vehicle(user), Vehicle.status != "retired").order_by(Document.expires_on, Document.id)
    if vehicle_id:
        query = query.where(Document.vehicle_id == vehicle_id)
    return [_out(d) for d in db.scalars(query)]


@router.post("/documents", response_model=sc.DocumentOut, status_code=201)
def create_document(body: sc.DocumentIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    get_vehicle(db, user, body.vehicle_id)
    document = Document(**body.model_dump())
    db.add(document)
    _save(db)
    return _out(document)


@router.put("/documents/{document_id}", response_model=sc.DocumentOut)
def update_document(document_id: int, body: sc.DocumentIn, user: User = Depends(manager), db: Session = Depends(get_db)):
    document = _get(db, user, document_id)
    vehicle = get_vehicle(db, user, body.vehicle_id)
    for k, v in body.model_dump(exclude={"vehicle_id"}).items():
        setattr(document, k, v)
    document.vehicle = vehicle
    _save(db)
    return _out(document)


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: int, user: User = Depends(manager), db: Session = Depends(get_db)):
    db.delete(_get(db, user, document_id))
    _save(db)
