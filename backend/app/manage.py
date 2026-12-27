"""Rescue commands for whoever runs the server.

python -m app.manage reset-password admin@example.com   sets a new password and switches two-step sign-in off
python -m app.manage check-share                        fails while the demo password or key is in use
"""

import getpass
import sys

from sqlalchemy import select

from . import genuine
from .config import DEMO_PASSWORD, INSECURE_SECRET, get_settings
from .db import SessionLocal
from .models import User
from .security import clear_two_step, hash_password, verify_password


def check_share() -> None:
    """Runs before the site gets a public test address, where anyone could try the demo password."""
    s = get_settings()
    with SessionLocal() as db:
        users = db.scalars(select(User).where(User.active)).all()
        weak = [u.email for u in users if verify_password(DEMO_PASSWORD, u.password_hash)]
    if weak:
        raise SystemExit(f"Not shared: {', '.join(weak)} still has the demo password. Change it under Settings, then try again.")
    if s.secret_key == INSECURE_SECRET:
        raise SystemExit("Not shared: set your own SECRET_KEY in .env, run docker compose up -d, then try again.")


def main() -> None:
    if sys.argv[1:] == ["check-share"]:
        return check_share()
    if len(sys.argv) != 3 or sys.argv[1] != "reset-password":
        raise SystemExit(__doc__)
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == sys.argv[2].strip().lower()))
        if user is None:
            raise SystemExit("Nobody has that email address")
        password = getpass.getpass("New password, at least 12 characters: ")
        try:
            genuine.not_about(genuine.strong_password(password), user.name, user.email)
        except ValueError as e:
            raise SystemExit(f"Nothing changed: {e}")
        user.password_hash = hash_password(password)
        user.end_sessions()
        clear_two_step(user)
        db.commit()
        print(f"{user.name} can sign in with the new password")


if __name__ == "__main__":
    main()
