"""Loopback desktop OAuth. The callback verifies the mailbox before saving any token."""

from __future__ import annotations

import json
import os
import secrets
import tempfile
import time
from threading import Lock
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from leads.google_auth import scopes
from leads.models import Mailbox
from leads.web.workspace_api import DB
from leads.workspace import mailbox_settings

router = APIRouter(prefix="/api/accounts")
_pending: dict[str, tuple[int, float, Flow]] = {}
_lock = Lock()


@router.post("/{slot}/connect")
def begin(slot: int, db: DB) -> dict[str, str]:
    box = db.get(Mailbox, slot)
    if not box or not box.email or box.provider != "gmail":
        raise HTTPException(409, "Save the Google mailbox address first.")
    settings = mailbox_settings(box)
    if settings.client_secret_path.is_file():
        config = json.loads(settings.client_secret_path.read_text(encoding="utf-8"))
    elif settings.google_client_id and settings.google_client_secret:
        config = {
            "installed": {
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret.get_secret_value(),
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        }
    else:
        raise HTTPException(409, "Configure the private Google desktop OAuth client first.")
    state = secrets.token_urlsafe(32)
    flow = Flow.from_client_config(
        config,
        scopes=scopes(settings),
        state=state,
        redirect_uri="http://localhost:3300/api/accounts/oauth/callback",
        autogenerate_code_verifier=True,
    )
    url, _ = flow.authorization_url(access_type="offline", prompt="consent", login_hint=box.email)
    with _lock:
        now = time.monotonic()
        for key in list(_pending):
            if _pending[key][1] < now:
                del _pending[key]
        _pending[state] = (slot, now + 600, flow)
    return {"url": url}


@router.get("/oauth/callback")
def callback(state: str, code: str, db: DB) -> Any:
    with _lock:
        pending = _pending.pop(state, None)
    if not pending or pending[1] < time.monotonic():
        raise HTTPException(400, "Sign-in expired. Start again from Email Accounts.")
    slot, _, flow = pending
    box = db.get_one(Mailbox, slot)
    try:
        flow.fetch_token(code=code)
        google = build("gmail", "v1", credentials=flow.credentials, cache_discovery=False)
        actual = google.users().getProfile(userId="me").execute()["emailAddress"]
    except Exception as exc:
        raise HTTPException(409, "Google could not confirm this sign-in.") from exc
    if actual.casefold() != (box.email or "").casefold() or not flow.credentials.refresh_token:
        raise HTTPException(
            409, "Google account or offline authorization did not match this mailbox."
        )
    settings = mailbox_settings(box)
    path = settings.secrets_dir / f"mailbox-{slot}.json"
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as out:
        out.write(flow.credentials.to_json())
    os.chmod(out.name, 0o600)
    os.replace(out.name, path)
    return RedirectResponse("/#accounts", status_code=303)
