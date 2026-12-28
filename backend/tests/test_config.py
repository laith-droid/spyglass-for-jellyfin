"""Values Docker makes out of comments (`GL_X=   # note` reaches the app as "# note")."""

import pytest

from app import setup_store
from app.config import Settings

COMMENT = "# long random string that signs the session cookie"


@pytest.mark.parametrize("value", [COMMENT, "     " + COMMENT])
def test_a_comment_never_becomes_a_secret(monkeypatch, value, caplog):
    for name in ("SESSION_SECRET", "HERMES_SECRET", "SEERR_SECRET", "GUEST_DRIVE_PATH"):
        monkeypatch.setenv(f"GL_{name}", value)
    cfg = Settings(_env_file=None)
    assert (cfg.session_secret, cfg.helpdesk_secret, cfg.seerr_secret) == ("", "", "")
    assert cfg.guest_drive_path is None
    assert not {"session_secret", "helpdesk_secret", "seerr_secret"} & cfg.model_fields_set
    assert "GL_SESSION_SECRET" in caplog.text and COMMENT not in caplog.text


def test_the_wizards_own_secret_is_used_instead(monkeypatch):
    monkeypatch.setenv("GL_SESSION_SECRET", COMMENT)
    cfg = Settings(_env_file=None)
    setup_store.apply({"session_secret": "saved-by-the-wizard"}, cfg)
    assert cfg.session_secret == "saved-by-the-wizard"


@pytest.mark.parametrize("value", ["#hunter2", "a # b", "secret#1"])
def test_a_real_value_with_a_hash_is_kept(monkeypatch, value):
    monkeypatch.setenv("GL_QBITTORRENT_PASSWORD", value)
    assert Settings(_env_file=None).qbittorrent_password == value
