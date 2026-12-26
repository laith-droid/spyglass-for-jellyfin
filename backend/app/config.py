"""Machine-specific settings come from the environment (see .env.example). No real values here."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GL_", env_file=".env", extra="ignore")

    # Where the compiled Svelte app lives (copied in by the Dockerfile).
    static_dir: Path = Path(__file__).resolve().parent.parent / "static"
    # SQLite file: budgets, request ledger, season ownership, tickets, announcements.
    database_path: Path = Path("data/spyglass.sqlite3")

    jellyfin_url: str = ""
    jellyfin_api_key: str = ""
    # Jellyfin address as guests' browsers reach it, for "Play" links. Empty: same as jellyfin_url.
    jellyfin_public_url: str = ""
    radarr_url: str = ""
    radarr_api_key: str = ""
    sonarr_url: str = ""
    sonarr_api_key: str = ""
    # Quality profiles guest requests are added with; size estimates use the medians of these
    # profiles. 0 means not set: estimates use the median over the whole library.
    radarr_quality_profile_id: int = 0
    sonarr_quality_profile_id: int = 0
    # Local hour (0-23) at which the daily size-estimate calibration runs (see app.calibrate).
    estimate_calibrate_hour: int = Field(default=4, ge=0, le=23)
    # Radarr root folder guest movies are added to (on the guest drive). Requests are refused while empty.
    radarr_guest_root_folder: str = ""
    # Sonarr root folder guest seasons are added to (on the guest drive). Season requests are refused
    # while empty. A series outside this folder is main library and never requestable by guests.
    sonarr_guest_root_folder: str = ""
    # Main library root folders and quality profiles, used only when an admin approves a
    # recommendation. Approving is refused while the folder or the profile (0) is not set.
    radarr_main_root_folder: str = ""
    sonarr_main_root_folder: str = ""
    radarr_main_quality_profile_id: int = 0
    sonarr_main_quality_profile_id: int = 0
    # qBittorrent Web UI, used only to remove a promoted title's seeding torrent. While the URL is
    # empty, promoting still moves the title and leaves its torrent alone.
    qbittorrent_url: str = ""
    qbittorrent_username: str = ""
    qbittorrent_password: str = ""
    # Category of guest downloads. Only torrents in this category are ever removed. Empty: none are.
    qbittorrent_guest_category: str = ""
    # Folder guest torrents download into, as qBittorrent sees it (its own mount path, which may
    # differ from Radarr/Sonarr's). A promoted title's torrent data is deleted only when it lies
    # under this folder. Empty: the torrent is removed and its files are always kept.
    qbittorrent_guest_downloads_path: str = ""

    # Mount point of the guest drive, used only to report "guest storage offline".
    guest_drive_path: Path = Path("/guest")

    # Signs the session cookie. Sign-in is refused while it is empty.
    session_secret: str = ""
    # Comma-separated Jellyfin user ids that get the admin role; everyone else is a guest.
    admin_user_ids: str = ""
    # Comma-separated Jellyfin user ids allowed to use this copy (e.g. a beta). Empty: everyone.
    # Admin ids are always allowed.
    allowed_user_ids: str = ""
    # New Jellyfin accounts join the fleet by themselves with 0 GB (only the stable copy turns this on).
    auto_add_users: bool = False
    # Jellyfin user id whose library access and display settings a new account copies. Empty: none.
    new_user_template_id: str = ""
    # IANA time zone (e.g. "Europe/Paris") where the Deck's "this week" / "this month" begin.
    timezone: str = "UTC"
    # Jellyfin user id credited on the Deck for titles nobody requested (the server owner). Empty: they
    # read "New on the server" and count for no one.
    deck_default_adder: str = ""
    # Send the session cookie only over HTTPS. Set to false for local http development.
    cookie_secure: bool = True

    # Shared secret the helper sends in the X-Helpdesk-Secret header to read open help-desk tickets.
    # While empty the endpoint is closed.
    helpdesk_secret: str = ""
    # Shared secret Seerr sends as its webhook "Authorization Header"; admin requests for guest
    # titles are then promoted to the main library. While empty the webhook is closed.
    seerr_secret: str = ""
    # Seerr's own address and API key, used only for lookups (search, discover, people: Seerr carries
    # TMDB). Not the webhook secret above. While either is empty, search uses Radarr/Sonarr alone.
    seerr_url: str = ""
    seerr_api_key: str = ""

    # Web Push (VAPID). Push notifications are off while either key is empty. The public key is the
    # base64url application server key browsers subscribe with; the private key is its base64url
    # (or PEM file path) counterpart. The subject is a "mailto:" or https URL push services may use
    # to reach the operator.
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = ""

    def push_enabled(self) -> bool:
        return bool(self.vapid_public_key and self.vapid_private_key and self.vapid_subject)

    def admin_ids(self) -> set[str]:
        return {part.strip().lower() for part in self.admin_user_ids.split(",") if part.strip()}

    def allowed_ids(self) -> set[str]:
        """Normalised GL_ALLOWED_USER_IDS; empty means every Jellyfin account may sign in."""
        return {normalise_id(part) for part in self.allowed_user_ids.split(",") if part.strip()}


def normalise_id(jellyfin_id: str) -> str:
    """Jellyfin ids appear with and without dashes and in either case; compare them without both."""
    return jellyfin_id.strip().lower().replace("-", "")


settings = Settings()
