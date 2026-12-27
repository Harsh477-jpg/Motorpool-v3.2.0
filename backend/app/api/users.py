from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .. import audit
from .. import schemas as sc
from ..access import found
from ..db import get_db
from ..models import Branch, User
from ..security import INVITE_MINUTES, admin, clear_two_step, create_reset_token, current_user, no_password
from .auth import set_password

router = APIRouter()


def check_branch(db: Session, role: str, branch_id: int | None) -> None:
    if branch_id is None:
        return
    if role == "admin":
        raise HTTPException(422, "Administrators always see the whole fleet, so they cannot have a branch")
    if db.get(Branch, branch_id) is None:
        raise HTTPException(422, "That branch does not exist")


@router.get("/users", response_model=list[sc.UserOut])
def list_users(_: User = Depends(admin), db: Session = Depends(get_db)):
    # Without those who signed up and never confirmed the address: anyone can type anything there.
    return db.scalars(select(User).where(or_(User.approved, User.email_verified_at.is_not(None))).order_by(User.name)).all()


@router.post("/users", response_model=sc.UserOut, status_code=201)
def create_user(body: sc.UserIn, _: User = Depends(admin), db: Session = Depends(get_db)):
    check_branch(db, body.role, body.branch_id)
    user = User(name=body.name, email=body.email, role=body.role, branch_id=body.branch_id, password_hash=no_password())
    if body.password:
        set_password(user, body.password)
    db.add(user)
    db.commit()
    return user


@router.post("/users/{user_id}/link")
def make_link(user_id: int, me: User = Depends(admin), db: Session = Depends(get_db)):
    """A link with which someone chooses their own password, for the administrator to pass on. Two-step sign-in stays as it was."""
    user = found(db.get(User, user_id), "User")
    if user.id == me.id:
        raise HTTPException(400, "Change your own password under Settings")
    if not user.active or not user.approved:
        raise HTTPException(409, "Give them access first")
    audit.record(db, me, "made a password link for", "person", user.name)
    db.commit()
    return {"path": f"/reset#{create_reset_token(user, INVITE_MINUTES)}", "days": INVITE_MINUTES // 1440}


@router.patch("/users/{user_id}", response_model=sc.UserOut)
def update_user(user_id: int, body: sc.UserPatch, me: User = Depends(admin), db: Session = Depends(get_db)):
    user = found(db.get(User, user_id), "User")
    if user.id == me.id and (body.active is False or body.role not in (None, "admin")):
        raise HTTPException(400, "You cannot remove your own administrator access")
    if user.id == me.id and (body.reset_two_step or body.password is not None):
        raise HTTPException(400, "Change your own sign-in under Settings, where your password is checked")
    if body.role is not None:
        user.role = body.role
    if "branch_id" in body.model_fields_set:
        user.branch_id = body.branch_id
    check_branch(db, user.role, user.branch_id)
    if body.active is not None:
        user.active = body.active
    if body.password is not None:
        set_password(user, body.password)
    if body.reset_two_step:
        clear_two_step(user)
    db.commit()
    return user


# ---------- Branches ----------


@router.get("/branches", response_model=list[sc.BranchOut])
def list_branches(user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = select(Branch).order_by(Branch.name)
    return db.scalars(query if user.branch_id is None else query.where(Branch.id == user.branch_id)).all()


@router.post("/branches", response_model=sc.BranchOut, status_code=201)
def create_branch(body: sc.BranchIn, _: User = Depends(admin), db: Session = Depends(get_db)):
    branch = Branch(name=body.name)
    db.add(branch)
    db.commit()
    return branch


@router.put("/branches/{branch_id}", response_model=sc.BranchOut)
def rename_branch(branch_id: int, body: sc.BranchIn, _: User = Depends(admin), db: Session = Depends(get_db)):
    branch = found(db.get(Branch, branch_id), "Branch")
    branch.name = body.name
    db.commit()
    return branch


@router.delete("/branches/{branch_id}", status_code=204)
def delete_branch(branch_id: int, _: User = Depends(admin), db: Session = Depends(get_db)):
    """Refused while anything belongs to it. Otherwise its people would suddenly see the whole fleet."""
    db.delete(found(db.get(Branch, branch_id), "Branch"))
    db.commit()
