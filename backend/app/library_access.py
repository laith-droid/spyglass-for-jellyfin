"""Let a Jellyfin account see the guest libraries, so a guest given space can watch what they request.

Only ever adds library ids to the account's policy; never takes access away. Called from the
admin endpoints only (Add account, saving a budget above 0).
"""

import logging
from pathlib import PurePosixPath

from app.config import settings
from app.integrations.jellyfin import JellyfinClient, JellyfinError

log = logging.getLogger(__name__)

FAILED = "Space saved, but the guest libraries could not be turned on in Jellyfin. Try saving again."
MISSING = (
    "Space saved, but Jellyfin has no library on the guest folders. Add one there, using the same "
    "folder path as Radarr and Sonarr, then save again."
)


class NoGuestLibrary(Exception):
    """Jellyfin answered, but no library covers a guest root folder: something the admin has to add."""


def _inside(location: str, root: PurePosixPath) -> bool:
    """`location` is `root` or below it, comparing whole path parts."""
    parts = PurePosixPath(location).parts
    return parts[: len(root.parts)] == root.parts


def _norm(folder_id: object) -> str:
    return str(folder_id).replace("-", "").lower()


def guest_roots() -> list[PurePosixPath]:
    roots = [settings.radarr_guest_root_folder, settings.sonarr_guest_root_folder]
    return [PurePosixPath(r) for r in roots if r.strip()]


def guest_library_ids(folders: list[dict], roots: list[PurePosixPath]) -> list[str] | None:
    """Ids of the libraries with a location inside each guest root, or None when a root has none."""
    found: list[str] = []
    for root in roots:
        hits = [
            str(f["ItemId"])
            for f in folders
            if f.get("ItemId")
            and any(isinstance(loc, str) and _inside(loc, root) for loc in f.get("Locations") or [])
        ]
        if not hits:
            return None
        found += [h for h in hits if _norm(h) not in {_norm(x) for x in found}]
    return found


def _has_all(policy: dict, ids: list[str]) -> bool:
    if policy.get("EnableAllFolders") is True:
        return True
    enabled = {_norm(x) for x in policy.get("EnabledFolders") or []}
    return all(_norm(i) in enabled for i in ids)


async def ensure_guest_libraries(jellyfin: JellyfinClient, jellyfin_id: str) -> bool | None:
    """Make sure the account can see every guest library. True when it can (now or already), False
    when Jellyfin failed or still says no, None when no guest root folder is configured. Raises
    NoGuestLibrary when a guest root folder has no library."""
    roots = guest_roots()
    if not roots:
        return None
    try:
        ids = guest_library_ids(await jellyfin.virtual_folders(), roots)
        if ids is None:
            log.warning("no Jellyfin library found inside a guest root folder")
            raise NoGuestLibrary
        policy = (await jellyfin.get_user(jellyfin_id)).get("Policy")
        if not isinstance(policy, dict):
            return False
        if _has_all(policy, ids):
            return True
        enabled = list(policy.get("EnabledFolders") or [])
        have = {_norm(x) for x in enabled}
        # The endpoint replaces the policy: send it back whole, with only the missing ids added.
        new_policy = {**policy, "EnabledFolders": enabled + [i for i in ids if _norm(i) not in have]}
        await jellyfin.set_user_policy(jellyfin_id, new_policy)
        after = (await jellyfin.get_user(jellyfin_id)).get("Policy")
        if isinstance(after, dict) and _has_all(after, ids):
            return True
        log.warning("Jellyfin did not keep the guest libraries on an account's policy")
        return False
    except (JellyfinError, ValueError, AttributeError, TypeError) as exc:
        log.warning("turning on guest libraries failed: %s", type(exc).__name__)
        return False
