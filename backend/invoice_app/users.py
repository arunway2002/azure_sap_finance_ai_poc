"""Who is asking. In Azure, Container Apps signs the user in and adds the name header; the API has no public address."""
from fastapi import Request

from . import config
from .config import AppError
from .db import row, rows

DEMO = ("anna.clerk", "max.manager", "dora.director")


def current_user(request: Request):
    name = request.headers.get("X-MS-CLIENT-PRINCIPAL-NAME") if config.AUTH_MODE == "entra" else DEMO[0]
    if not name:
        raise AppError("Please sign in.", 401)
    chosen = request.headers.get("X-Demo-User")
    if chosen and config.DEMO_USERS:
        if chosen not in DEMO:
            raise AppError("Unknown demo user.", 403)
        return chosen
    return name


def profile(name):
    found = row("SELECT approver_role FROM ap.app_user WHERE user_name = %s", (name,))
    return {"user": name, "role": found["approver_role"] if found else "Accounts payable clerk",
            "demo_users": rows("SELECT user_name, approver_role FROM ap.app_user WHERE user_name = ANY(%s) ORDER BY 1", (list(DEMO),))
            if config.DEMO_USERS else []}
