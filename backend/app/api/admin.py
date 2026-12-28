"""Admin-only endpoints under `/api/admin`: guest budgets with usage, the recommendations queue,
and promoting guest titles to the main library.

Every route depends on `AdminUser`, so guests get 403 and signed-out callers 401.
"""

import logging
from collections.abc import AsyncIterator
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from pydantic import AfterValidator, BaseModel, Field

from app import admin, arrival, calibrate, db, guide, library_access, new_users, promote, push
from app.api.auth import get_jellyfin, jellyfin_failed
from app.api.estimate import get_arrs
from app.api.recommendations import RecommendationOut
from app.api.space import SpaceRequestOut, space_out
from app.api.tickets import TicketOut, issue_words, ticket_out
from app.api.usage import get_tracker
from app.auth import DB, AdminUser, role_for
from app.config import normalise_id, settings
from app.integrations.arr import ArrError
from app.integrations.jellyfin import JellyfinClient, JellyfinError
from app.integrations.qbittorrent import QbitClient
from app.integrations.radarr import RadarrClient
from app.integrations.sonarr import SonarrClient
from app.playlists import sync_user_from_settings
from app.usage import UsageTracker

log = logging.getLogger(__name__)
router = APIRouter(prefix="/admin")

MAX_BUDGET = 1024**5  # 1 PiB: anything above is a typo
TEMPLATE_FAILED = "Template settings could not be copied."


def get_main_config() -> admin.MainConfig:
    return admin.MainConfig.from_settings()


class UserOut(BaseModel):
    id: int
    name: str
    role: str
    budget: int
    # Bytes on disk and requests on their way; movies/tv are None while Radarr/Sonarr cannot be reached.
    movies: int | None
    tv: int | None
    reserved: int
    # Flares (help-desk tickets) not resolved yet, and when the user last made a request.
    open_flares: int = 0
    last_request_at: str | None = None
    # Their waiting "more space" request, if any.
    space_request: SpaceRequestOut | None = None
    # Their downloaded titles Jellyfin still does not list a day later (see app.arrival).
    not_in_jellyfin: int = 0


class BudgetIn(BaseModel):
    budget: int = Field(ge=0, le=MAX_BUDGET)
    # Goes to the guest's Log, as plain text, when this budget grants their waiting space request.
    message: str = Field(default="", max_length=1000)


class BudgetSavedOut(BaseModel):
    # True: the account can see the guest libraries in Jellyfin; False: turning them on failed
    # (`warning` says so); None: nothing was tried (budget 0, or no guest root folder set).
    guest_libraries: bool | None = None
    warning: str = ""


class AddedUserOut(UserOut, BudgetSavedOut):
    pass


async def _grant_libraries(jellyfin: JellyfinClient, jellyfin_id: str, budget: int) -> BudgetSavedOut:
    """With space above 0, let the account see the guest libraries. Never takes access away."""
    if budget <= 0:
        return BudgetSavedOut()
    try:
        ok = await library_access.ensure_guest_libraries(jellyfin, jellyfin_id)
    except library_access.NoGuestLibrary:
        return BudgetSavedOut(guest_libraries=False, warning=library_access.MISSING)
    return BudgetSavedOut(guest_libraries=ok, warning=library_access.FAILED if ok is False else "")


class SpaceDeclineIn(BaseModel):
    message: str = Field(default="", max_length=1000)


def gb_text(n: int) -> str:
    """Bytes as decimal GB for a Log entry: "50 GB", "12.5 GB"."""
    return f"{round(n / 1e9, 1):g} GB"


class AdminRecommendationOut(RecommendationOut):
    user_name: str


def _rec_out(row) -> AdminRecommendationOut:
    return AdminRecommendationOut(**{k: row[k] for k in AdminRecommendationOut.model_fields})


@router.get("/users")
async def users(
    _admin: AdminUser, conn: DB, usage: Annotated[UsageTracker, Depends(get_tracker)]
) -> list[UserOut]:
    """Everyone in the fleet (signed in, or added by an admin), with budget and usage."""
    known = usage.ready
    if not known:
        try:
            await usage.refresh_from_settings()
            known = True
        except ArrError:
            log.warning("usage refresh for the admin page failed")
    flares = db.burning_ticket_counts(conn)
    last = db.last_request_times(conn)
    asks = db.waiting_space_requests(conn)
    unlisted = arrival.overdue_counts(conn)
    out = []
    for row in db.all_users(conn):
        mine = usage.get(row["id"])
        out.append(
            UserOut(
                id=row["id"],
                name=row["name"],
                role=role_for(row["jellyfin_id"]),
                budget=row["budget_bytes"],
                movies=mine.movies if known else None,
                tv=mine.tv if known else None,
                reserved=db.reserved_bytes(conn, row["id"]),
                open_flares=flares.get(row["id"], 0),
                last_request_at=last.get(row["id"]),
                space_request=space_out(asks[row["id"]]) if row["id"] in asks else None,
                not_in_jellyfin=unlisted.get(row["id"], 0),
            )
        )
    return out


class VerdictIn(BaseModel):
    # rescued = fixed; lost = could not be fixed. The message goes to the user's Log as plain text.
    verdict: Literal["rescued", "lost"]
    message: str = Field(default="", max_length=1000)


VERDICT = {
    "rescued": ("fixed", "Fixed: {title}"),
    "lost": ("closed", "Could not be fixed: {title}"),
}


@router.get("/users/{user_id}/tickets")
def user_tickets(user_id: int, _admin: AdminUser, conn: DB) -> list[TicketOut]:
    """One user's flares, newest first (for that user's page on the Bridge)."""
    if db.get_user(conn, user_id) is None:
        raise HTTPException(404, "No such user")
    return [ticket_out(r) for r in db.tickets_of(conn, user_id)]


@router.post("/tickets/{ticket_id}/resolve")
async def resolve_ticket(ticket_id: int, body: VerdictIn, admin_user: AdminUser, conn: DB) -> TicketOut:
    """Resolve a flare and post the verdict to its owner's Log (with a push, when set up)."""
    ticket = db.get_ticket(conn, ticket_id)
    if ticket is None:
        raise HTTPException(404, "No such ticket")
    if ticket["status"] not in db.TICKET_BURNING:
        raise HTTPException(409, "That flare is already resolved")
    status, title = VERDICT[body.verdict]
    row = db.set_ticket_status(conn, ticket_id, status)
    db.log_event(conn, admin_user.id, "ticket_resolved", f"ticket {ticket_id}: {status}")
    conn.commit()
    # The Log entry names every problem the flare had, then the admin's message.
    text = "\n".join(p for p in (issue_words(ticket), body.message.strip()) if p)
    log_title = title.format(title=ticket["title"])
    db.add_announcement(conn, log_title, text, ticket["user_id"], kind=body.verdict)
    await push.announced(conn, log_title, text, ticket["user_id"])
    return ticket_out(row)


class JellyfinUserOut(BaseModel):
    jellyfin_id: str
    name: str


class AddUserIn(BaseModel):
    # Jellyfin ids are GUIDs (hex, with or without dashes); anything else never reaches Jellyfin.
    jellyfin_id: str = Field(min_length=1, max_length=64, pattern=r"^[0-9A-Fa-f-]+$")
    budget: int = Field(ge=0, le=MAX_BUDGET)


def _enabled(jf_user: dict) -> bool:
    return bool(jf_user.get("Id")) and not (jf_user.get("Policy") or {}).get("IsDisabled", False)


@router.get("/jellyfin-users")
async def jellyfin_users(
    _admin: AdminUser, conn: DB, jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)]
) -> list[JellyfinUserOut]:
    """Enabled Jellyfin accounts that are not in the fleet yet, by name: only id and name."""
    try:
        everyone = await jellyfin.list_users()
    except JellyfinError as exc:
        raise jellyfin_failed(exc) from None
    fleet = {row["jellyfin_id"] for row in db.all_users(conn)}
    out = [
        JellyfinUserOut(jellyfin_id=str(u["Id"]), name=str(u.get("Name") or ""))
        for u in everyone
        if isinstance(u, dict) and _enabled(u) and str(u["Id"]) not in fleet
    ]
    return sorted(out, key=lambda u: (u.name.casefold(), u.jellyfin_id))


@router.post("/users", status_code=201)
async def add_user(
    body: AddUserIn,
    admin_user: AdminUser,
    conn: DB,
    jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)],
) -> AddedUserOut:
    """Put a Jellyfin account in the fleet before its first sign-in, with a budget. A brand-new
    account first gets the template account's settings (see app.new_users). With a budget above 0
    it also turns on the guest libraries for the account in Jellyfin. The account stays added, with
    its budget, when either of those fails. Id and name come from Jellyfin's answer, so first
    sign-in lands on this same row."""
    try:
        jf_user = await jellyfin.find_user(body.jellyfin_id)
    except JellyfinError as exc:
        raise jellyfin_failed(exc) from None
    if jf_user is None or not _enabled(jf_user):
        raise HTTPException(404, "No such account on Jellyfin")
    # The same form sign-in stores (see app.api.auth.login).
    jellyfin_id = str(jf_user["Id"])
    if db.user_by_jellyfin_id(conn, jellyfin_id) is not None:
        raise HTTPException(409, "That account is already in the fleet")
    role = role_for(jellyfin_id)
    brand_new = new_users.is_brand_new(conn, jellyfin_id)
    row = db.upsert_user(conn, jellyfin_id, str(jf_user.get("Name") or jellyfin_id), role)
    db.set_budget(conn, row["id"], body.budget)
    db.log_event(conn, admin_user.id, "user_added", f"user {row['id']}: {body.budget}")
    # Seen before any await (this commits), so the watcher can never copy a second time.
    db.mark_users_seen(conn, [normalise_id(jellyfin_id)])
    # Before the libraries: the copy replaces the account's library list, the grant only adds to it.
    skipped = "not a new account"
    if brand_new:
        skipped = await new_users.copy_for_bridge_add(jellyfin, jellyfin_id)
    note = f" ({skipped})" if skipped else ""
    db.log_event(
        conn,
        admin_user.id,
        "template_copy",
        f"user {row['id']}: template copied: {'no' if skipped else 'yes'}{note}",
    )
    conn.commit()
    libraries = await _grant_libraries(jellyfin, jellyfin_id, body.budget)
    if skipped == new_users.COPY_FAILED:
        libraries.warning = f"{TEMPLATE_FAILED} {libraries.warning}".strip()
    # Someone who has never signed in owns nothing yet.
    return AddedUserOut(
        id=row["id"],
        name=row["name"],
        role=role,
        budget=body.budget,
        movies=0,
        tv=0,
        reserved=0,
        **libraries.model_dump(),
    )


@router.put("/users/{user_id}/budget")
async def set_budget(
    user_id: int,
    body: BudgetIn,
    admin_user: AdminUser,
    conn: DB,
    jellyfin: Annotated[JellyfinClient, Depends(get_jellyfin)],
) -> BudgetSavedOut:
    """Set the budget. One larger than before grants the user's waiting space request (one Log
    entry for them); a smaller or equal one leaves it waiting. A budget above 0 also turns on the
    guest libraries for the account in Jellyfin; the budget is saved even when that fails."""
    before = db.get_user(conn, user_id)
    if before is None or not db.set_budget(conn, user_id, body.budget):
        raise HTTPException(404, "No such user")
    db.log_event(conn, admin_user.id, "budget_set", f"user {user_id}: {body.budget}")
    granted = None
    if body.budget > before["budget_bytes"]:
        granted = db.close_space_request(conn, user_id, "granted")
    if granted is not None:
        db.log_event(conn, admin_user.id, "space_granted", f"space request {granted['id']}")
    conn.commit()
    if granted is not None:
        await _tell(conn, user_id, f"You have {gb_text(body.budget)} now", body.message)
    return await _grant_libraries(jellyfin, before["jellyfin_id"], body.budget)


@router.post("/users/{user_id}/space-request/decline")
async def decline_space(
    user_id: int, body: SpaceDeclineIn, admin_user: AdminUser, conn: DB
) -> SpaceRequestOut:
    """Close the user's waiting space request without changing the budget (one Log entry for them)."""
    if db.get_user(conn, user_id) is None:
        raise HTTPException(404, "No such user")
    row = db.close_space_request(conn, user_id, "declined")
    if row is None:
        raise HTTPException(409, "Nothing is waiting from this account")
    db.log_event(conn, admin_user.id, "space_declined", f"space request {row['id']}")
    conn.commit()
    await _tell(conn, user_id, "No extra space right now", body.message)
    return space_out(row)


async def _tell(conn, user_id: int, title: str, message: str) -> None:
    """A Log entry (and a push, when set up) for that one user. The admin's message is plain text."""
    text = message.strip()
    db.add_announcement(conn, title, text, user_id)
    await push.announced(conn, title, text, user_id)


class EstimatesOut(BaseModel):
    # Median absolute percentage error of the live model (0.12 = 12%); None with nothing to score.
    error: float | None
    n: int  # finished guest downloads it was scored on
    tuned_at: str | None  # newest calibration run (UTC ISO), None before the first


@router.get("/estimates")
def estimates(_admin: AdminUser, conn: DB) -> EstimatesOut:
    """How accurate the size estimates are, from the newest calibration run."""
    row = calibrate.latest_run(conn)
    if row is None:
        return EstimatesOut(error=None, n=0, tuned_at=None)
    live = row["mdape_after"] if row["adopted"] else row["mdape_before"]
    return EstimatesOut(error=live, n=row["n"], tuned_at=row["created_at"])


@router.get("/recommendations")
def recommendations(
    _admin: AdminUser, conn: DB, state: Literal["pending", "approved", "declined", "all"] = "pending"
) -> list[AdminRecommendationOut]:
    """The queue: pending ones by default (`?state=all` for every one), oldest first."""
    return [_rec_out(r) for r in db.all_recommendations(conn, None if state == "all" else state)]


@router.post("/recommendations/{rec_id}/approve")
async def approve(
    rec_id: int,
    admin_user: AdminUser,
    conn: DB,
    arrs: Annotated[tuple[RadarrClient, SonarrClient], Depends(get_arrs)],
    cfg: Annotated[admin.MainConfig, Depends(get_main_config)],
) -> AdminRecommendationOut:
    radarr, sonarr = arrs
    try:
        row = await admin.approve(
            conn, rec_id=rec_id, admin_id=admin_user.id, cfg=cfg, radarr=radarr, sonarr=sonarr
        )
    except admin.NotApproved as exc:
        raise HTTPException(exc.status_code, exc.reason) from None
    except ArrError:
        raise HTTPException(502, "Radarr or Sonarr is not reachable right now") from None
    return _rec_out(row)


class GuestTitleOut(BaseModel):
    media_type: Literal["movie", "series"]
    tmdb_id: int | None
    tvdb_id: int | None
    title: str
    owners: list[str]  # names, one per owner
    seasons: list[int]  # owned season numbers of a series; empty for a movie


class PromoteIn(BaseModel):
    tmdb_id: int | None = None
    tvdb_id: int | None = None


class PromotedOut(BaseModel):
    title: str
    freed: int  # bytes that left guests' budgets, all owners together
    torrents_removed: int
    warning: str


def get_promote_config() -> promote.PromoteConfig:
    return promote.PromoteConfig.from_settings()


async def get_qbit() -> AsyncIterator[QbitClient | None]:
    if not settings.qbittorrent_url:
        yield None
        return
    async with QbitClient.from_settings() as qbit:
        yield qbit


@router.get("/guest-titles")
def guest_titles(_admin: AdminUser, conn: DB) -> list[GuestTitleOut]:
    """Every guest-owned movie and series (a series once, with its owned seasons), by title."""
    out: dict[tuple, GuestTitleOut] = {}
    for row in db.all_owned(conn):
        if row["media_type"] == "movie":
            key = ("movie", row["tmdb_id"])
            item = out.setdefault(
                key,
                GuestTitleOut(
                    media_type="movie",
                    tmdb_id=row["tmdb_id"],
                    tvdb_id=None,
                    title=row["title"],
                    owners=[],
                    seasons=[],
                ),
            )
        else:
            key = ("series", row["tvdb_id"])
            item = out.setdefault(
                key,
                GuestTitleOut(
                    media_type="series",
                    tmdb_id=None,
                    tvdb_id=row["tvdb_id"],
                    title=row["title"],
                    owners=[],
                    seasons=[],
                ),
            )
            item.seasons.append(row["season_number"])
        if row["user_name"] not in item.owners:
            item.owners.append(row["user_name"])
    return list(out.values())


@router.post("/promote")
async def promote_title(
    body: PromoteIn,
    admin_user: AdminUser,
    conn: DB,
    arrs: Annotated[tuple[RadarrClient, SonarrClient], Depends(get_arrs)],
    qbit: Annotated[QbitClient | None, Depends(get_qbit)],
    usage: Annotated[UsageTracker, Depends(get_tracker)],
    cfg: Annotated[promote.PromoteConfig, Depends(get_promote_config)],
    background: BackgroundTasks,
) -> PromotedOut:
    """Move a guest title (`tmdb_id` for a movie, `tvdb_id` for a series) to the main library."""
    radarr, sonarr = arrs
    try:
        done = await promote.promote(
            conn,
            admin_id=admin_user.id,
            admin_name=admin_user.name,
            tmdb_id=body.tmdb_id,
            tvdb_id=body.tvdb_id,
            cfg=cfg,
            radarr=radarr,
            sonarr=sonarr,
            qbit=qbit,
            usage=usage,
        )
    except promote.NotPromoted as exc:
        raise HTTPException(exc.status_code, exc.reason) from None
    except ArrError:
        raise HTTPException(502, "Radarr or Sonarr is not reachable right now; nothing was moved") from None
    for user_id in done.freed:
        background.add_task(sync_user_from_settings, user_id)
    return PromotedOut(
        title=done.title,
        freed=sum(done.freed.values()),
        torrents_removed=done.torrents_removed,
        warning=done.warning,
    )


@router.post("/recommendations/{rec_id}/decline")
def decline(rec_id: int, admin_user: AdminUser, conn: DB) -> AdminRecommendationOut:
    try:
        row = admin.decline(conn, rec_id=rec_id, admin_id=admin_user.id)
    except admin.NotApproved as exc:
        raise HTTPException(exc.status_code, exc.reason) from None
    return _rec_out(row)


def _guide_url(value: str) -> str:
    """A plain web address the guide can print and link to."""
    value = value.strip().rstrip("/")
    try:
        parts = urlsplit(value)
        _ = parts.port
    except ValueError:
        raise ValueError("not a valid address") from None
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise ValueError("must be a plain http:// or https:// address")
    if not value.isascii() or not value.isprintable() or " " in value:
        raise ValueError("must be a plain http:// or https:// address")
    return value


GuideUrl = Annotated[str, Query(max_length=200), AfterValidator(_guide_url)]


def guide_details(
    _admin: AdminUser,
    connection: Literal["tailscale", "web"],
    spyglass: GuideUrl,
    jellyfin: GuideUrl,
    device: Annotated[str, Query(max_length=63, pattern=r"^[A-Za-z0-9_-]*$")] = "",
) -> guide.Details:
    if connection == "tailscale" and not device:
        raise HTTPException(422, "Enter the server's name in Tailscale")
    return guide.Details(connection=connection, device=device, spyglass=spyglass, jellyfin=jellyfin)


GuideDetails = Annotated[guide.Details, Depends(guide_details)]


@router.get("/guide")
def guide_pages(details: GuideDetails) -> list[guide.Page]:
    """The guest guide's pages, for the preview. Nothing is stored."""
    return guide.pages(details)


@router.get("/guide.pdf")
def guide_pdf(details: GuideDetails) -> Response:
    """The same pages as a PDF to send to a guest."""
    name = 'attachment; filename="Spyglass guest guide.pdf"'
    headers = {"Content-Disposition": name, "Cache-Control": "no-store"}
    return Response(guide.pdf(details), media_type="application/pdf", headers=headers)
