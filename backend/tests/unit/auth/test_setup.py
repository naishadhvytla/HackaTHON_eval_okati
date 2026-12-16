"""Where the public keys come from, and the script for the first administrator."""

import pytest

from app import config as app_config
from app.auth.tokens import open_verifier
from scripts import bootstrap_admin
from tests.support.api import settings

URL = "https://project.supabase.example"


async def test_the_keys_come_from_our_own_project() -> None:
    assert open_verifier(settings()) is None
    for url in (URL, f"{URL}/"):
        verifier = open_verifier(settings(supabase_url=url))
        assert verifier is not None
        assert verifier.issuer == f"{URL}/auth/v1"
        await verifier.aclose()


@pytest.mark.parametrize(
    "arguments", [[], ["no-address"], ["a@x.test", "b@x.test"], ["a@x.test", "", ""]]
)
def test_the_script_needs_an_address_and_then_an_id(
    arguments: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert bootstrap_admin.main(arguments) == 2
    assert "Usage" in capsys.readouterr().out


def test_the_script_needs_the_database(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(app_config, "load_settings", settings)
    assert bootstrap_admin.main(["a@x.test"]) == 2
    assert "DATABASE_URL" in capsys.readouterr().out
