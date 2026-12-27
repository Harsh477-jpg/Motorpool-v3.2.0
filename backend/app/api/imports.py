from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from .. import audit, importer
from .. import schemas as sc
from ..db import get_db
from ..features import later
from ..models import User
from ..security import current_user, manager
from .auth import can_email_links, send_link

Kind = Literal["vehicles", "drivers", "fuel", "users"]
NAMES = {"vehicles": "vehicles", "drivers": "drivers", "fuel": "fuel bills", "users": "people"}
router = APIRouter()


@router.get("/import/{kind}/template.csv")
def template(kind: Kind, _: User = Depends(current_user), db: Session = Depends(get_db)):
    _offered(db, kind)
    return Response(importer.template(kind), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{kind}-template.csv"'})


@router.post("/import/{kind}", response_model=sc.ImportOut)
async def import_file(kind: Kind, request: Request, save: bool = False, user: User = Depends(manager), db: Session = Depends(get_db)):
    """The body is the file itself. Without save=true, it only checks the rows."""
    if kind == "users" and user.role != "admin":
        raise HTTPException(403, "Only an administrator can do this")
    _offered(db, kind)
    content = b""
    async for chunk in request.stream():
        content += chunk
        if len(content) > importer.MAX_BYTES:
            raise HTTPException(413, "The file is larger than 2 MB")
    return await run_in_threadpool(_run, db, user, kind, content, save)


def _offered(db: Session, kind: str) -> None:
    if kind == "fuel":
        later(db=db)


def _run(db: Session, user: User, kind: str, content: bytes, save: bool) -> dict:
    good, bad = importer.parse(db, user, kind, content)
    saved = 0
    if save and not bad:
        db.info.pop("actor", None)  # one line in the activity log instead of one for each row
        rows = importer.save(db, user, kind, good)
        audit.record(db, user, "imported", detail=f"{len(good)} {NAMES[kind]}")
        db.commit()
        if kind == "users" and can_email_links():
            for person in rows:
                send_link(db, person, invite=True)
            db.commit()
        saved = len(good)
    return {"rows": len(good) + len(bad), "saved": saved, "problems": bad[:100]}
