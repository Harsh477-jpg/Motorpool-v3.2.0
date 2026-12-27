"""Choices for the whole fleet: how much of Motorpool to show, and the notice for drivers."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import audit, notice
from .. import schemas as sc
from ..db import get_db
from ..features import everything, fleet_settings
from ..models import User
from ..security import admin

router = APIRouter()


@router.get("/fleet")
def show(_: User = Depends(admin), db: Session = Depends(get_db)):
    text = notice.current(db)[1]
    return {"all_features": everything(db), "notice": text, "own_notice": text != notice.standard()}


@router.put("/fleet", status_code=204)
def change(body: sc.FleetIn, me: User = Depends(admin), db: Session = Depends(get_db)):
    row = fleet_settings(db)
    if body.all_features is not None and body.all_features != row.all_features:
        row.all_features = body.all_features
        audit.record(db, me, "switched on" if body.all_features else "switched off", "all features")
    if body.notice is not None:
        text = "\n".join(line.rstrip() for line in body.notice.strip().splitlines())
        text = None if text in ("", notice.standard()) else text
        if text != row.notice:
            row.notice = text
            audit.record(db, me, "changed", "notice for drivers")
    db.commit()
