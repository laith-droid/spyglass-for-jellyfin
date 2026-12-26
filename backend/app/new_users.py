"""New Jellyfin accounts join the fleet by themselves, with 0 GB.

Every 15 minutes (only when `GL_AUTO_ADD_USERS` is on) the watcher lists Jellyfin's accounts. The
first run only records the ids that exist then (table `seen_jellyfin_users`) and adds nobody, so
accounts that are deliberately off Spyglass stay off. After that, an id not seen before is added
like `POST /api/admin/users` with a budget of 0. Disabled accounts are left alone (and looked at
again later), admins and people already in the fleet are just marked seen, and a failed add is
tried again on the next run.

With `GL_NEW_USER_TEMPLATE_ID` set, a newly added account gets a short list of the template
account's settings copied once; so does a not-yet-seen account that an admin adds on the Bridge
before the watcher gets to it (`copy_for_bridge_add`). Everything else, `IsAdministrator` and
passwords above all, is never touched: the account's own current policy and configuration are read
first and only the listed fields change.
"""

import asyncio
import logging
import sqlite3

from app import db, push
from app.auth import role_for
from app.config import normalise_id, settings
from app.integrations.jellyfin import JellyfinClient, JellyfinError

log = logging.getLogger(__name__)

INTERVAL_SECONDS = 15 * 60

POLICY_FIELDS = (
    "EnableAllFolders",
    "EnabledFolders",
    "RemoteClientBitrateLimit",
    "MaxActiveSessions",
    "EnableContentDownloading",
    "EnableContentDeletion",
    "EnableLiveTvAccess",
    "EnableLiveTvManagement",
)
CONFIGURATION_FIELDS = (
    "AudioLanguagePreference",
    "PlayDefaultAudioTrack",
    "SubtitleLanguagePreference",
    "SubtitleMode",
    "LatestItemsExcludes",
    "MyMediaExcludes",
    "OrderedViews",
)

COPY_FAILED = "template copy failed"


def enabled() -> bool:
    return bool(settings.auto_add_users and settings.jellyfin_url and settings.jellyfin_api_key)


def _is_enabled(jf_user: dict) -> bool:
    policy = jf_user.get("Policy")
    return not (isinstance(policy, dict) and policy.get("IsDisabled") is True)


def _merged(current: dict, template: dict, fields: tuple[str, ...]) -> dict:
    """`current` with only the listed fields taken from `template` (when it has them)."""
    return {**current, **{f: template[f] for f in fields if f in template}}


async def copy_template(jf: JellyfinClient, template: dict, jellyfin_id: str) -> bool:
    """Copy the listed settings from the template account onto the new one. False on a Jellyfin failure."""
    try:
        mine = await jf.get_user(jellyfin_id)
        policy, config = mine.get("Policy"), mine.get("Configuration")
        if not isinstance(policy, dict) or not isinstance(config, dict):
            return False
        t_policy = template.get("Policy") if isinstance(template.get("Policy"), dict) else {}
        t_config = template.get("Configuration") if isinstance(template.get("Configuration"), dict) else {}
        await jf.set_user_policy(jellyfin_id, _merged(policy, t_policy, POLICY_FIELDS))
        await jf.set_user_configuration(jellyfin_id, _merged(config, t_config, CONFIGURATION_FIELDS))
        return True
    except (JellyfinError, ValueError, AttributeError, TypeError) as exc:
        log.warning("copying the template account's settings failed: %s", type(exc).__name__)
        return False


def is_brand_new(conn: sqlite3.Connection, jellyfin_id: str) -> bool:
    """The watch has started and has never seen this account."""
    return db.user_watch_started(conn) and normalise_id(jellyfin_id) not in db.seen_user_ids(conn)


async def copy_for_bridge_add(jf: JellyfinClient, jellyfin_id: str) -> str:
    """The same one-time copy for a brand-new account an admin adds on the Bridge. Returns why nothing
    was copied, or "" when the settings were copied. Never raises for a Jellyfin failure."""
    template_id = settings.new_user_template_id.strip()
    if not template_id:
        return "no template account set"
    if role_for(jellyfin_id) == "admin":
        return "admin account"
    if normalise_id(template_id) == normalise_id(jellyfin_id):
        return "the template account itself"
    try:
        template = await jf.find_user(template_id)
    except (JellyfinError, ValueError) as exc:
        log.warning("reading the template account failed: %s", type(exc).__name__)
        return COPY_FAILED
    if template is None:
        return "template account not found"
    return "" if await copy_template(jf, template, jellyfin_id) else COPY_FAILED


async def _tell_admins(conn: sqlite3.Connection, name: str) -> None:
    title = f"{name} joined Spyglass with 0 GB. Give them space on the Bridge."
    for user in db.all_users(conn):
        if role_for(user["jellyfin_id"]) == "admin":
            db.add_announcement(conn, title, "", user_id=user["id"])
            await push.announced(conn, title, "", user["id"])


async def check(conn: sqlite3.Connection, jf: JellyfinClient) -> list[str]:
    """One run. Returns the names added. A Jellyfin failure while listing raises and changes nothing."""
    users = [u for u in await jf.list_users() if isinstance(u, dict) and u.get("Id")]
    ids = [normalise_id(str(u["Id"])) for u in users]
    if not db.user_watch_started(conn):
        db.mark_users_seen(conn, ids, start=True)
        return []
    seen = db.seen_user_ids(conn)
    template_id = settings.new_user_template_id.strip()
    template: dict | None = None
    template_read = False
    added: list[str] = []
    for user, norm in zip(users, ids, strict=True):
        if norm in seen:
            continue
        jellyfin_id = str(user["Id"])
        if not _is_enabled(user):
            continue
        if role_for(jellyfin_id) == "admin" or db.user_by_jellyfin_id(conn, jellyfin_id) is not None:
            db.mark_users_seen(conn, [norm])
            continue
        if template_id and not template_read:
            # A Jellyfin failure here raises before anything is added; the next run starts over.
            template = await jf.find_user(template_id)
            template_read = True
        name = str(user.get("Name") or jellyfin_id)
        row = db.upsert_user(conn, jellyfin_id, name, "guest")
        db.set_budget(conn, row["id"], 0)
        conn.commit()
        copied = False
        note = ""
        if template_id and template is None:
            note = " (template account not found)"
        elif template is not None:
            copied = await copy_template(jf, template, jellyfin_id)
            if not copied:
                note = " (template copy failed)"
        db.log_event(
            conn,
            None,
            "user_auto_added",
            f"user {row['id']}: 0, template copied: {'yes' if copied else 'no'}{note}",
        )
        db.mark_users_seen(conn, [norm])
        added.append(name)
        await _tell_admins(conn, name)
    return added


async def run_periodic(interval: float = INTERVAL_SECONDS, sleep=asyncio.sleep) -> None:
    """Check forever. A Jellyfin outage or any other failure is logged and tried again next time."""
    while True:
        try:
            conn = db.connect(settings.database_path)
            try:
                async with JellyfinClient(settings.jellyfin_url, settings.jellyfin_api_key) as jf:
                    await check(conn, jf)
            finally:
                conn.close()
        except Exception:
            log.exception("new-account check failed")
        await sleep(interval)
