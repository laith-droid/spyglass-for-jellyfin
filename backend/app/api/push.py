"""Web Push subscriptions: `GET /api/push/key`, `POST /api/push/subscribe`, `POST /api/push/unsubscribe`.

A subscription is stored for the signed-in user only. Its endpoint must be on a known browser push
service, so the server never posts to an address a guest made up (such as a service on the LAN).
"""

from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import db
from app.auth import DB, CurrentUser
from app.config import settings

router = APIRouter()

# Push services of Chrome/Edge/Android, Firefox, Safari/iOS and Windows.
PUSH_HOST_SUFFIXES = (".googleapis.com", ".mozilla.com", ".push.apple.com", ".notify.windows.com")


class KeysIn(BaseModel):
    p256dh: str = Field(min_length=1, max_length=200)
    auth: str = Field(min_length=1, max_length=100)


class SubscriptionIn(BaseModel):
    """The browser's `PushSubscription.toJSON()`."""

    endpoint: str = Field(min_length=1, max_length=1000)
    keys: KeysIn


class UnsubscribeIn(BaseModel):
    endpoint: str = Field(min_length=1, max_length=1000)


class KeyOut(BaseModel):
    enabled: bool
    public_key: str  # empty while push is off


def push_service(endpoint: str) -> bool:
    """True when `endpoint` is an https URL on a known browser push service."""
    parts = urlsplit(endpoint)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and parts.port in (None, 443) and host.endswith(PUSH_HOST_SUFFIXES)


@router.get("/push/key")
def push_key(_user: CurrentUser) -> KeyOut:
    """The VAPID public key the browser subscribes with."""
    enabled = settings.push_enabled()
    return KeyOut(enabled=enabled, public_key=settings.vapid_public_key if enabled else "")


@router.post("/push/subscribe", status_code=204)
def subscribe(body: SubscriptionIn, user: CurrentUser, conn: DB) -> None:
    if not settings.push_enabled():
        raise HTTPException(503, "Notifications are not set up")
    if not push_service(body.endpoint):
        raise HTTPException(422, "Not a browser push service")
    db.save_push_subscription(conn, user.id, body.endpoint, body.keys.p256dh, body.keys.auth)


@router.post("/push/unsubscribe", status_code=204)
def unsubscribe(body: UnsubscribeIn, user: CurrentUser, conn: DB) -> None:
    """Remove this device's subscription. Someone else's is left alone; unknown is fine (idempotent)."""
    db.delete_push_subscription(conn, body.endpoint, user.id)
