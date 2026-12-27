from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import schemas as sc
from ..access import whole_fleet_only
from ..db import get_db
from ..models import User, WorkingHours
from ..security import current_user, manager

router = APIRouter()


@router.get("/working-hours", response_model=sc.WorkingHours)
def show_hours(_: User = Depends(current_user), db: Session = Depends(get_db)):
    return _row(db)


@router.put("/working-hours", response_model=sc.WorkingHours)
def set_hours(body: sc.WorkingHours, user: User = Depends(manager), db: Session = Depends(get_db)):
    whole_fleet_only(user)  # the hours are shared by every branch
    row = _row(db)
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    db.commit()
    return row


def _row(db: Session) -> WorkingHours:
    row = db.get(WorkingHours, 1)
    if row is None:  # off until someone switches it on
        row = WorkingHours(id=1)
        db.add(row)
        db.commit()
    return row
