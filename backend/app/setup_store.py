"""What the setup wizard saved: one JSON file next to the database, laid over the environment.

The environment always wins: a saved value only fills a setting that GL_* leaves unset or empty. An
install configured entirely by environment never reads or writes this file's values.
"""

import json
import logging
import os
import secrets
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter, ValidationError

from app.config import Settings, settings

log = logging.getLogger("uvicorn.error")

# The only settings the wizard may save. Anything else in the file is ignored.
SAVED_FIELDS = (
    "jellyfin_url",
    "jellyfin_api_key",
    "jellyfin_public_url",
    "radarr_url",
    "radarr_api_key",
    "radarr_quality_profile_id",
    "radarr_guest_root_folder",
    "radarr_main_root_folder",
    "radarr_main_quality_profile_id",
    "sonarr_url",
    "sonarr_api_key",
    "sonarr_quality_profile_id",
    "sonarr_guest_root_folder",
    "sonarr_main_root_folder",
    "sonarr_main_quality_profile_id",
    "seerr_url",
    "seerr_api_key",
    "admin_user_ids",
    "session_secret",
    "cookie_secure",
    "timezone",
    "vapid_public_key",
    "vapid_private_key",
    "vapid_subject",
)


def path(cfg: Settings = settings) -> Path:
    return cfg.database_path.parent / "settings.json"


def _open_to_saved(cfg: Settings, field: str) -> bool:
    """Whether the environment left this setting for the wizard: not set at all, or set to nothing."""
    if field not in cfg.model_fields_set:
        return True
    value = getattr(cfg, field)
    return value == "" or (value == 0 and not isinstance(value, bool))


def apply(values: dict[str, Any], cfg: Settings = settings) -> None:
    """Lay saved values over `cfg` in place, so every module that imported it sees them."""
    fields = {f: values[f] for f in SAVED_FIELDS if f in values and _open_to_saved(cfg, f)}
    checked: dict[str, Any] = {}
    for field, value in fields.items():
        info = Settings.model_fields[field]
        try:
            checked[field] = TypeAdapter(info.annotation).validate_python(value)
        except ValidationError:
            # The name only: the value may be a key.
            log.warning("settings.json: ignoring an invalid value for %s", field)
    # Around pydantic's own setattr on purpose: it would mark the field as set by the environment.
    for field, value in checked.items():
        cfg.__dict__[field] = value


def conflicts(values: dict[str, Any], cfg: Settings = settings) -> list[str]:
    """Names of GL_* variables already set to something else, which would silently win over `values`."""
    return [
        f"GL_{f.upper()}"
        for f in SAVED_FIELDS
        if f in values and not _open_to_saved(cfg, f) and getattr(cfg, f) != values[f]
    ]


def load(cfg: Settings = settings) -> None:
    """Read the saved file at startup. A missing file is normal; a broken one is reported and skipped."""
    try:
        values = json.loads(path(cfg).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except (OSError, ValueError) as exc:
        log.error("settings.json could not be read (%s); the saved setup is not used", type(exc).__name__)
        return
    if isinstance(values, dict):
        apply(values, cfg)


def save(values: dict[str, Any], cfg: Settings = settings) -> None:
    """Write the file in one step, readable by this app's user only (it holds API keys)."""
    target = path(cfg)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".settings-{secrets.token_hex(4)}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump({f: values[f] for f in SAVED_FIELDS if f in values}, file, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def needed(cfg: Settings = settings) -> bool:
    """Whether nobody could sign in yet, so the setup wizard is what a visitor should see.

    A missing admin does not count: people can sign in to such an install, so it must stay as it is."""
    return not (cfg.jellyfin_url and cfg.jellyfin_api_key and cfg.session_secret)
