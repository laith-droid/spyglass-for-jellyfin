"""First-time setup: a wizard in the browser instead of a long .env file.

Open only while nobody could sign in yet (`setup_store.needed`), and closed for good once it finishes.
Every step needs the one-time code printed in the server log, so whoever finds the page first cannot
claim the server or use it to reach other addresses. The administrator proves who they are with their
Jellyfin login; Spyglass then makes its own API key there. Keys and the Jellyfin session stay in this
process until the last step writes them to settings.json; none of them is ever sent to the browser.
"""

import asyncio
import hmac
import logging
import secrets
from pathlib import PurePosixPath
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit
from zoneinfo import available_timezones

import httpx
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import APIRouter, Depends, Header, HTTPException
from itsdangerous.encoding import base64_encode
from pydantic import AfterValidator, BaseModel, Field

from app import background, setup_store
from app.config import settings
from app.guest_storage import storage
from app.integrations.arr import ArrClient, ArrError
from app.integrations.jellyfin import JellyfinAuthError, JellyfinClient, JellyfinError
from app.integrations.radarr import RadarrClient
from app.integrations.seerr import SeerrClient, SeerrError
from app.integrations.sonarr import SonarrClient

# uvicorn's own logger, so the code shows in the container log without any logging setup.
log = logging.getLogger("uvicorn.error")

router = APIRouter(prefix="/setup")

KEY_NAME = "Spyglass"
# A wrong code costs this long, so the code cannot be guessed by trying.
WRONG_CODE_DELAY = 1.0


def _server_url(value: str) -> str:
    value = value.strip().rstrip("/")
    try:
        parts = urlsplit(value)
        _ = parts.port
    except ValueError:
        raise ValueError("not a valid address") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("must start with http:// or https://")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("must be a plain address")
    return value


ServerUrl = Annotated[str, Field(min_length=1, max_length=500), AfterValidator(_server_url)]
ArrKind = Literal["radarr", "sonarr"]


class Wizard:
    """The one setup in progress. In memory only: a restart starts over, with a new code."""

    def __init__(self) -> None:
        self.code = ""
        self.lock = asyncio.Lock()
        self.jellyfin: dict[str, str] = {}
        self.arrs: dict[str, dict[str, Any]] = {}
        self.seerr: dict[str, str] = {}

    def announce(self) -> None:
        """Make this start's code and print it where only the person running the server can read it."""
        self.__init__()
        raw = secrets.token_hex(8).upper()
        self.code = "-".join(raw[i : i + 4] for i in range(0, 16, 4))
        log.warning(
            "Spyglass is not set up yet. Open it in a browser and enter this setup code: %s", self.code
        )


wizard = Wizard()

# Tests point these at fake servers.
transport: httpx.AsyncBaseTransport | None = None


async def setup_open(x_setup_code: Annotated[str | None, Header()] = None) -> None:
    if not setup_store.needed():
        raise HTTPException(404, "Spyglass is already set up")
    given = "".join(c for c in (x_setup_code or "").upper() if c.isalnum())
    if not wizard.code or not hmac.compare_digest(given.encode(), wizard.code.replace("-", "").encode()):
        await asyncio.sleep(WRONG_CODE_DELAY)
        raise HTTPException(401, "That setup code is not right. It is in the Spyglass container's log.")


Open = Depends(setup_open)


class Status(BaseModel):
    needed: bool


@router.get("")
def status() -> Status:
    return Status(needed=setup_store.needed())


@router.post("/code", dependencies=[Open], status_code=204)
def check_code() -> None:
    """Only checks the code, so the wizard can say it is wrong before asking for anything else."""


class JellyfinBody(BaseModel):
    url: ServerUrl
    username: str = Field(min_length=1, max_length=256)
    password: str = Field(default="", max_length=1024)


class JellyfinFound(BaseModel):
    server: str
    version: str
    admin: str


async def _end_jellyfin_session() -> None:
    """Sign the previous attempt out of Jellyfin, best effort."""
    old, wizard.jellyfin = wizard.jellyfin, {}
    if old:
        try:
            async with JellyfinClient(old["url"], "", transport=transport) as jf:
                await jf.close_session(old["token"])
        except JellyfinError:
            log.info("setup: the Jellyfin session could not be signed out")


@router.post("/jellyfin", dependencies=[Open])
async def connect_jellyfin(body: JellyfinBody) -> JellyfinFound:
    async with wizard.lock, JellyfinClient(body.url, "", transport=transport) as jf:
        try:
            server, version = await jf.server_info()
        except JellyfinError:
            raise HTTPException(
                502, "No Jellyfin answered at that address. Use one the Spyglass container can reach."
            ) from None
        try:
            user, token = await jf.open_session(body.username.strip(), body.password)
        except JellyfinAuthError:
            raise HTTPException(400, "Jellyfin did not accept that username and password") from None
        except JellyfinError:
            raise HTTPException(502, "Jellyfin answered, but the sign-in failed. Try again.") from None
        if not (user.get("Policy") or {}).get("IsAdministrator"):
            try:
                await jf.close_session(token)
            except JellyfinError:
                pass
            raise HTTPException(403, "That account is not a Jellyfin administrator")
        await _end_jellyfin_session()
        name = str(user.get("Name") or body.username)
        wizard.jellyfin = {"url": body.url, "token": token, "admin_id": str(user["Id"]), "name": name}
        return JellyfinFound(server=server, version=version, admin=name)


class ArrBody(BaseModel):
    url: ServerUrl
    api_key: str = Field(min_length=1, max_length=256)


class Profile(BaseModel):
    id: int
    name: str


class ArrFound(BaseModel):
    version: str
    root_folders: list[str]
    profiles: list[Profile]


@router.post("/arr/{kind}", dependencies=[Open])
async def connect_arr(kind: ArrKind, body: ArrBody) -> ArrFound:
    """Check one address and key, and list what the wizard offers to choose from."""
    client: type[ArrClient] = RadarrClient if kind == "radarr" else SonarrClient
    key = body.api_key.strip()
    try:
        async with client(body.url, key, transport=transport) as arr:
            about = await arr.system_status()
            if about.app_name.lower() != kind:
                other = about.app_name if about.app_name in ("Radarr", "Sonarr") else "something else"
                raise HTTPException(400, f"That address is {other}, not {client.service}")
            folders = await arr.root_folders()
            profiles = await arr.quality_profiles()
    except ArrError as exc:
        if exc.status_code in (401, 403):
            raise HTTPException(400, f"{client.service} did not accept that API key") from None
        raise HTTPException(
            502, f"No {client.service} answered at that address. Use one the Spyglass container can reach."
        ) from None
    except ValueError:
        raise HTTPException(400, "That API key has characters a key can't have") from None
    found = ArrFound(
        version=about.version,
        root_folders=[f.path for f in folders],
        profiles=[Profile(id=p.id, name=p.name) for p in profiles],
    )
    wizard.arrs[kind] = {"url": body.url, "api_key": key, "found": found}
    return found


@router.post("/seerr", dependencies=[Open], status_code=204)
async def connect_seerr(body: ArrBody) -> None:
    key = body.api_key.strip()
    try:
        async with SeerrClient(body.url, key, transport=transport) as seerr:
            await seerr.check_key()
    except (SeerrError, ValueError):
        raise HTTPException(502, "Seerr did not answer, or did not accept that API key") from None
    wizard.seerr = {"url": body.url, "api_key": key}


class ArrChoice(BaseModel):
    guest_root: str = Field(min_length=1, max_length=1000)
    main_root: str = Field(min_length=1, max_length=1000)
    guest_profile: int = Field(gt=0)
    main_profile: int = Field(gt=0)


class FinishBody(BaseModel):
    # Where guests' browsers reach Jellyfin and Spyglass.
    jellyfin_public_url: ServerUrl
    spyglass_url: ServerUrl
    timezone: str = Field(default="UTC", max_length=64)
    radarr: ArrChoice
    sonarr: ArrChoice
    use_seerr: bool = False


class Finished(BaseModel):
    guest_drive_online: bool
    notifications: bool


def _folder(path: str) -> PurePosixPath:
    # Windows paths too: Radarr and Sonarr report their own system's separators.
    return PurePosixPath(path.replace("\\", "/"))


def _checked(kind: ArrKind, choice: ArrChoice) -> dict[str, Any]:
    """The settings for one arr, after checking each choice against what that server offered."""
    service = kind.capitalize()
    arr = wizard.arrs.get(kind)
    if not arr:
        raise HTTPException(409, f"Connect {service} first")
    found: ArrFound = arr["found"]
    if not {choice.guest_root, choice.main_root} <= set(found.root_folders):
        raise HTTPException(400, f"{service} no longer has one of those folders. Connect it again.")
    if not {choice.guest_profile, choice.main_profile} <= {p.id for p in found.profiles}:
        raise HTTPException(400, f"{service} no longer has one of those quality profiles. Connect it again.")
    guest, main = _folder(choice.guest_root), _folder(choice.main_root)
    # Spyglass tells guest titles from the main library by folder, and only deletes in the guest one.
    if guest.is_relative_to(main) or main.is_relative_to(guest):
        raise HTTPException(400, f"{service}: the guest folder and the main folder must be separate")
    return {
        f"{kind}_url": arr["url"],
        f"{kind}_api_key": arr["api_key"],
        f"{kind}_guest_root_folder": choice.guest_root,
        f"{kind}_main_root_folder": choice.main_root,
        f"{kind}_quality_profile_id": choice.guest_profile,
        f"{kind}_main_quality_profile_id": choice.main_profile,
    }


def vapid_keys() -> tuple[str, str]:
    """A new Web Push key pair: (public, private), both base64url as the browser and pywebpush want."""
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    private = key.private_numbers().private_value.to_bytes(32, "big")
    return base64_encode(public).decode(), base64_encode(private).decode()


@router.post("/finish", dependencies=[Open])
async def finish(body: FinishBody) -> Finished:
    async with wizard.lock:
        # Two tabs finishing at once: the second finds the work done.
        if not setup_store.needed():
            raise HTTPException(404, "Spyglass is already set up")
        jellyfin = wizard.jellyfin
        if not jellyfin:
            raise HTTPException(409, "Connect Jellyfin first")
        if body.timezone not in available_timezones():
            raise HTTPException(400, "Unknown time zone")
        values = _checked("radarr", body.radarr) | _checked("sonarr", body.sonarr)
        if body.use_seerr:
            if not wizard.seerr:
                raise HTTPException(409, "Connect Seerr first")
            values |= {"seerr_url": wizard.seerr["url"], "seerr_api_key": wizard.seerr["api_key"]}

        https = body.spyglass_url.startswith("https://")
        # Forced by the environment, a "secure" cookie would lock everyone out over plain http.
        if not https and "cookie_secure" in settings.model_fields_set and settings.cookie_secure:
            raise HTTPException(
                409,
                "GL_COOKIE_SECURE is true in the container's environment, so nobody could sign in over "
                "plain http. Remove it and restart, or use an https address.",
            )
        values |= {
            "jellyfin_url": jellyfin["url"],
            "jellyfin_public_url": body.jellyfin_public_url,
            "admin_user_ids": jellyfin["admin_id"],
        }
        # Answers the environment would overrule must not look accepted.
        if clash := setup_store.conflicts(values):
            raise HTTPException(
                409,
                f"Already set in the container's environment: {', '.join(clash)}. Remove them and restart.",
            )
        values |= {
            "session_secret": secrets.token_hex(32),
            # Over plain http a browser would drop a "secure" cookie, and nobody could sign in.
            "cookie_secure": https,
            "timezone": body.timezone,
        }
        if https:
            # Browsers only allow notifications over https; the address is the contact push services see.
            public, private = vapid_keys()
            values |= {
                "vapid_public_key": public,
                "vapid_private_key": private,
                "vapid_subject": body.spyglass_url,
            }
        try:
            async with JellyfinClient(jellyfin["url"], "", transport=transport) as jf:
                values["jellyfin_api_key"] = await jf.create_api_key(jellyfin["token"], KEY_NAME)
        except JellyfinError:
            raise HTTPException(
                502, "Jellyfin did not make an API key for Spyglass. Connect Jellyfin again and retry."
            ) from None
        try:
            setup_store.save(values)
        except OSError as exc:
            log.error("setup: could not write settings.json (%s)", type(exc).__name__)
            # Nothing uses the new key, so it must not stay behind in Jellyfin.
            try:
                async with JellyfinClient(jellyfin["url"], "", transport=transport) as jf:
                    await jf.delete_api_key(jellyfin["token"], values["jellyfin_api_key"])
            except JellyfinError:
                log.warning('setup: an unused "%s" API key is left in Jellyfin; delete it there', KEY_NAME)
            raise HTTPException(
                500, "Spyglass can't write to its data folder. Check the folder's owner, then try again."
            ) from None
        setup_store.apply(values)
        await _end_jellyfin_session()
        wizard.__init__()
        online = await storage.refresh(0, transport=transport)
        background.start()
        log.info("setup finished")
        # Not known is not offline: only warn about a folder that is really missing.
        return Finished(guest_drive_online=online is not False, notifications=settings.push_enabled())
