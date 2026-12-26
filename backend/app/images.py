"""Image links the API hands out. Every poster, backdrop and thumbnail is served by Spyglass itself
(`/api/img/...`, see api/img.py), never straight from Jellyfin, TMDB or TVDB: browsers on https refuse
`http` images, and phones should not pull 1 MB originals from third-party hosts."""

import re
from urllib.parse import quote, urlsplit

# Kind -> pixel width asked of Jellyfin. TMDB only serves fixed sizes, hence the "w..." names.
JELLYFIN_WIDTH = {"poster": 342, "thumb": 120}
TMDB_SIZE = {"poster": "w342", "backdrop": "w1280"}
TVDB_KINDS = ("poster", "backdrop")

TMDB_HOST = "image.tmdb.org"
TVDB_HOST = "artworks.thetvdb.com"
TMDB_FILE = re.compile(r"^[A-Za-z0-9_-]{1,100}\.(jpg|png|webp)$")
TVDB_SEGMENT = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,100}$")
ITEM_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")


def jellyfin_image(item_id: str, kind: str = "poster") -> str:
    return f"/api/img/jf/{quote(item_id, safe='')}/{kind}"


def tvdb_path_ok(path: str) -> bool:
    parts = path.split("/")
    return 1 <= len(parts) <= 8 and all(TVDB_SEGMENT.match(p) and ".." not in p for p in parts)


def remote_image(url: str | None, kind: str) -> str | None:
    """The Spyglass link for a TMDB or TVDB https image URL, or None for anything else."""
    if not url:
        return None
    parts = urlsplit(url)
    if parts.scheme != "https":
        return None
    if parts.hostname == TMDB_HOST and kind in TMDB_SIZE:
        # /t/p/<size>/<file>
        segs = parts.path.strip("/").split("/")
        if len(segs) == 4 and segs[:2] == ["t", "p"] and TMDB_FILE.match(segs[3]):
            return f"/api/img/tmdb/{kind}/{segs[3]}"
    elif parts.hostname == TVDB_HOST and kind in TVDB_KINDS:
        path = parts.path.strip("/")
        if tvdb_path_ok(path):
            return f"/api/img/tvdb/{kind}/{path}"
    return None
