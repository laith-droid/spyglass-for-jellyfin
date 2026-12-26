"""The watcher that puts new Jellyfin accounts on the Bridge with 0 GB."""

import copy
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app import new_users
from app.api.auth import get_jellyfin
from app.auth import SESSION_COOKIE, make_session
from app.config import settings
from app.integrations.jellyfin import JellyfinClient, JellyfinError
from app.main import app

ADMIN = "ad000000000000000000000000000001"
OLD = "a0000000000000000000000000000001"
NEW = "b0000000000000000000000000000002"
OFF = "c0000000000000000000000000000003"
TEMPLATE = "e0000000000000000000000000000005"


def account(uid, name, **policy):
    return {
        "Id": uid,
        "Name": name,
        "Policy": {
            "IsAdministrator": False,
            "IsDisabled": False,
            "EnableAllFolders": False,
            "EnabledFolders": [],
            "RemoteClientBitrateLimit": 0,
            "MaxActiveSessions": 0,
            "EnableContentDownloading": True,
            "EnableContentDeletion": False,
            "EnableLiveTvAccess": True,
            "EnableLiveTvManagement": False,
            "AuthenticationProviderId": "default",
            **policy,
        },
        "Configuration": {
            "AudioLanguagePreference": "",
            "PlayDefaultAudioTrack": True,
            "SubtitleLanguagePreference": "",
            "SubtitleMode": "Default",
            "LatestItemsExcludes": [],
            "MyMediaExcludes": [],
            "OrderedViews": [],
            "RememberAudioSelections": True,
        },
    }


class FakeJellyfin:
    def __init__(self):
        self.accounts = {
            OLD: account(OLD, "Old"),
            ADMIN: account(ADMIN, "Captain", IsAdministrator=True),
            TEMPLATE: account(
                TEMPLATE,
                "Template",
                IsAdministrator=True,
                EnableAllFolders=False,
                EnabledFolders=["lib1", "lib2"],
                RemoteClientBitrateLimit=8000000,
                MaxActiveSessions=2,
                EnableContentDownloading=False,
                EnableContentDeletion=True,
                EnableLiveTvAccess=False,
                EnableLiveTvManagement=True,
            ),
        }
        t = self.accounts[TEMPLATE]["Configuration"]
        t.update(
            AudioLanguagePreference="eng",
            PlayDefaultAudioTrack=False,
            SubtitleLanguagePreference="eng",
            SubtitleMode="Always",
            LatestItemsExcludes=["x"],
            MyMediaExcludes=["y"],
            OrderedViews=["lib2", "lib1"],
            RememberAudioSelections=False,
        )
        self.down = False
        self.writes: list[tuple[str, str, dict]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("refused")
        path = request.url.path
        if request.method == "GET" and path == "/Users":
            return httpx.Response(200, json=list(self.accounts.values()))
        parts = path.strip("/").split("/")
        if parts[0] == "Users" and len(parts) >= 2:
            acc = self.accounts.get(parts[1])
            if acc is None:
                return httpx.Response(404)
            if request.method == "GET" and len(parts) == 2:
                return httpx.Response(200, json=copy.deepcopy(acc))
            if request.method == "POST" and parts[2] in ("Policy", "Configuration"):
                body = json.loads(request.content)
                self.writes.append((parts[1], parts[2], body))
                acc[parts[2]] = body
                return httpx.Response(204)
        return httpx.Response(500)


@pytest.fixture
def server():
    return FakeJellyfin()


@pytest.fixture
async def jf(server):
    async with JellyfinClient(
        "http://jellyfin.test", "k", transport=httpx.MockTransport(server.handler)
    ) as c:
        yield c


@pytest.fixture(autouse=True)
def config(monkeypatch):
    monkeypatch.setattr(settings, "admin_user_ids", ADMIN)
    monkeypatch.setattr(settings, "new_user_template_id", "")


def add(server, uid, name, **policy):
    server.accounts[uid] = account(uid, name, **policy)


def events(db):
    return [r["kind"] for r in db.execute("SELECT kind FROM events")]


@pytest.mark.anyio
async def test_first_run_adds_nobody_and_records_existing_ids(db, jf, server):
    assert await new_users.check(db, jf) == []
    assert dbmod.all_users(db) == []
    assert dbmod.seen_user_ids(db) == {OLD, ADMIN, TEMPLATE}
    # Still nobody on the second run: they were all there before.
    assert await new_users.check(db, jf) == []
    assert dbmod.all_users(db) == []


@pytest.mark.anyio
async def test_later_new_account_is_added_once_with_zero_budget(db, jf, server):
    admin = dbmod.upsert_user(db, ADMIN, "Captain", "admin")
    await new_users.check(db, jf)
    add(server, NEW, "Newbie")
    assert await new_users.check(db, jf) == ["Newbie"]
    assert await new_users.check(db, jf) == []
    row = dbmod.user_by_jellyfin_id(db, NEW)
    assert row["budget_bytes"] == 0 and row["role"] == "guest" and row["name"] == "Newbie"
    assert events(db) == ["user_auto_added"]
    detail = db.execute("SELECT detail FROM events").fetchone()["detail"]
    assert "template copied: no" in detail
    notes = dbmod.announcements_for(db, admin["id"])
    assert [n["title"] for n in notes] == ["Newbie joined Spyglass with 0 GB. Give them space on the Bridge."]
    assert server.writes == []


@pytest.mark.anyio
async def test_disabled_admin_and_known_accounts_are_skipped(db, jf, server):
    await new_users.check(db, jf)
    add(server, OFF, "Off", IsDisabled=True)
    add(server, "d0000000000000000000000000000004", "Known")
    dbmod.upsert_user(db, "d0000000000000000000000000000004", "Known", "guest")
    new_admin = "ad000000000000000000000000000009"
    monkey_admins = f"{ADMIN},{new_admin}"
    settings.admin_user_ids = monkey_admins
    try:
        add(server, new_admin, "Second", IsAdministrator=True)
        assert await new_users.check(db, jf) == []
    finally:
        settings.admin_user_ids = ADMIN
    assert dbmod.user_by_jellyfin_id(db, OFF) is None
    assert dbmod.user_by_jellyfin_id(db, new_admin) is None
    # A disabled account is added once it is enabled.
    server.accounts[OFF]["Policy"]["IsDisabled"] = False
    assert await new_users.check(db, jf) == ["Off"]


@pytest.mark.anyio
async def test_template_copies_only_the_listed_fields(db, jf, server, monkeypatch):
    monkeypatch.setattr(settings, "new_user_template_id", TEMPLATE)
    await new_users.check(db, jf)
    add(server, NEW, "Newbie")
    await new_users.check(db, jf)
    policy = server.accounts[NEW]["Policy"]
    t_policy = server.accounts[TEMPLATE]["Policy"]
    for field in new_users.POLICY_FIELDS:
        assert policy[field] == t_policy[field]
    assert policy["IsAdministrator"] is False
    assert policy["AuthenticationProviderId"] == "default"
    config = server.accounts[NEW]["Configuration"]
    t_config = server.accounts[TEMPLATE]["Configuration"]
    for field in new_users.CONFIGURATION_FIELDS:
        assert config[field] == t_config[field]
    assert config["RememberAudioSelections"] is True
    assert all("Password" not in json.dumps(w[2]) for w in server.writes)
    detail = db.execute("SELECT detail FROM events").fetchone()["detail"]
    assert "template copied: yes" in detail


@pytest.mark.anyio
async def test_missing_template_still_adds_the_person(db, jf, server, monkeypatch):
    monkeypatch.setattr(settings, "new_user_template_id", "f" * 32)
    await new_users.check(db, jf)
    add(server, NEW, "Newbie")
    assert await new_users.check(db, jf) == ["Newbie"]
    assert server.writes == []
    detail = db.execute("SELECT detail FROM events").fetchone()["detail"]
    assert "template copied: no" in detail and "template account not found" in detail


@pytest.mark.anyio
async def test_outage_changes_nothing_and_is_retried(db, jf, server):
    await new_users.check(db, jf)
    add(server, NEW, "Newbie")
    server.down = True
    with pytest.raises(Exception):  # noqa: B017 - any Jellyfin failure
        await new_users.check(db, jf)
    assert dbmod.user_by_jellyfin_id(db, NEW) is None
    server.down = False
    assert await new_users.check(db, jf) == ["Newbie"]


@pytest.mark.anyio
async def test_outage_on_first_run_records_nothing(db, jf, server):
    server.down = True
    with pytest.raises(Exception):  # noqa: B017
        await new_users.check(db, jf)
    assert not dbmod.user_watch_started(db)


def test_off_by_default_runs_nothing(monkeypatch):
    monkeypatch.setattr(settings, "jellyfin_url", "http://jellyfin.test")
    monkeypatch.setattr(settings, "jellyfin_api_key", "k")
    monkeypatch.setattr(settings, "auto_add_users", False)
    assert not new_users.enabled()
    monkeypatch.setattr(settings, "auto_add_users", True)
    assert new_users.enabled()


GB = 10**9
NEW_ADMIN = "ad000000000000000000000000000009"


@pytest.fixture
def bridge(db, server, monkeypatch):
    """A signed-in admin on the Bridge API, against the fake Jellyfin, with the watch started."""
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "radarr_guest_root_folder", "")
    monkeypatch.setattr(settings, "sonarr_guest_root_folder", "")
    monkeypatch.setattr(settings, "new_user_template_id", TEMPLATE)

    async def override():
        async with JellyfinClient(
            "http://jellyfin.test", "k", transport=httpx.MockTransport(server.handler)
        ) as c:
            yield c

    app.dependency_overrides[get_jellyfin] = override
    client = TestClient(app, base_url="https://testserver")
    admin = dbmod.upsert_user(db, ADMIN, "Captain", "admin")
    client.cookies.set(SESSION_COOKIE, make_session(admin["id"]))
    dbmod.mark_users_seen(db, [OLD, ADMIN], start=True)
    yield client
    app.dependency_overrides.clear()


def bridge_add(client, uid):
    r = client.post("/api/admin/users", json={"jellyfin_id": uid, "budget": 50 * GB})
    assert r.status_code == 201, r.text
    assert r.json()["budget"] == 50 * GB
    return r.json()


def copy_events(db):
    return [r["detail"] for r in db.execute("SELECT detail FROM events WHERE kind = 'template_copy'")]


def test_bridge_add_of_a_new_account_copies_the_template(db, server, bridge):
    add(server, NEW, "Newbie")

    assert bridge_add(bridge, NEW)["warning"] == ""

    mine, template = server.accounts[NEW], server.accounts[TEMPLATE]
    for field in new_users.POLICY_FIELDS:
        assert mine["Policy"][field] == template["Policy"][field]
    for field in new_users.CONFIGURATION_FIELDS:
        assert mine["Configuration"][field] == template["Configuration"][field]
    assert mine["Policy"]["IsAdministrator"] is False
    assert NEW in dbmod.seen_user_ids(db)
    row = dbmod.user_by_jellyfin_id(db, NEW)
    assert copy_events(db) == [f"user {row['id']}: template copied: yes"]


@pytest.mark.anyio
async def test_watcher_after_a_bridge_add_copies_nothing(db, jf, server, bridge):
    dbmod.mark_users_seen(db, [TEMPLATE])
    add(server, NEW, "Newbie")
    bridge_add(bridge, NEW)
    server.writes.clear()

    assert await new_users.check(db, jf) == []

    assert server.writes == []
    assert dbmod.user_by_jellyfin_id(db, NEW)["budget_bytes"] == 50 * GB


def test_bridge_add_of_a_seen_account_writes_nothing(db, server, bridge):
    bridge_add(bridge, OLD)

    assert server.writes == []
    assert copy_events(db)[0].endswith("template copied: no (not a new account)")


def test_bridge_add_before_the_watch_started_writes_nothing(db, server, bridge):
    db.execute("DELETE FROM user_watch")
    db.commit()
    add(server, NEW, "Newbie")

    bridge_add(bridge, NEW)

    assert server.writes == []


@pytest.mark.parametrize(
    ("template_id", "reason"),
    [("", "no template account set"), ("f" * 32, "template account not found")],
)
def test_bridge_add_without_a_template(db, server, bridge, monkeypatch, template_id, reason):
    monkeypatch.setattr(settings, "new_user_template_id", template_id)
    add(server, NEW, "Newbie")

    assert bridge_add(bridge, NEW)["warning"] == ""

    assert server.writes == []
    assert copy_events(db)[0].endswith(f"template copied: no ({reason})")


def test_bridge_add_keeps_the_account_when_jellyfin_refuses_the_copy(db, server, bridge, monkeypatch):
    add(server, NEW, "Newbie")

    async def refuse(*_args):
        raise JellyfinError("Jellyfin policy update returned 500")

    monkeypatch.setattr(JellyfinClient, "set_user_policy", refuse)

    assert bridge_add(bridge, NEW)["warning"] == "Template settings could not be copied."

    assert dbmod.user_by_jellyfin_id(db, NEW)["budget_bytes"] == 50 * GB
    assert NEW in dbmod.seen_user_ids(db)
    assert copy_events(db)[0].endswith("template copied: no (template copy failed)")


def test_bridge_add_never_copies_onto_the_template_account(db, server, bridge):
    bridge_add(bridge, TEMPLATE)

    assert server.writes == []
    assert copy_events(db)[0].endswith("(the template account itself)")


def test_bridge_add_never_copies_onto_an_admin(db, server, bridge, monkeypatch):
    monkeypatch.setattr(settings, "admin_user_ids", f"{ADMIN},{NEW_ADMIN}")
    add(server, NEW_ADMIN, "Second", IsAdministrator=True)

    bridge_add(bridge, NEW_ADMIN)

    assert server.writes == []
    assert copy_events(db)[0].endswith("(admin account)")
