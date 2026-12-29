"""The links to the app: the names people click, the names it is built with, the names released."""

import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import release_draft  # noqa: E402

LINK = re.compile(r"releases/latest/download/([\w.-]+)")
PAGES = ("README.md", "docs/start.md", "docs/desktop.md")


@pytest.mark.parametrize("page", PAGES)
def test_every_download_somebody_can_click_is_in_the_release(page):
    linked = set(LINK.findall((ROOT / page).read_text(encoding="utf-8")))
    assert linked == set(release_draft.APP)


def test_what_is_released_is_what_is_built():
    build = yaml.safe_load((ROOT / "desktop/electron-builder.yml").read_text(encoding="utf-8"))
    assert {build[kind]["artifactName"] for kind in ("nsis", "dmg", "deb", "appImage")} == set(release_draft.APP)


@pytest.mark.parametrize("page", PAGES)
def test_a_mac_is_told_how_to_open_an_app_that_is_not_signed(page):
    assert release_draft.UNQUARANTINE in (ROOT / page).read_text(encoding="utf-8")


def test_the_app_is_built_for_a_release_and_never_for_a_pull_request():
    # yaml reads the key `on` as true
    on = yaml.safe_load((ROOT / ".github/workflows/desktop.yml").read_text(encoding="utf-8"))[True]
    assert set(on) == {"workflow_dispatch", "workflow_call"}


@pytest.fixture
def github(monkeypatch):
    """A repository with no release of this version, and a record of what was asked of it."""
    asked = []

    def run(*args):
        asked.append(args)
        if args[:3] == ("gh", "release", "view"):
            return subprocess.CompletedProcess(args, 1, "", "release not found")
        return subprocess.CompletedProcess(args, 0, "[]" if args[:2] == ("gh", "api") else "", "")

    monkeypatch.setattr(release_draft, "_run", run)
    monkeypatch.setenv("REPO", "owner/repo")
    monkeypatch.setenv("SHA", "abcdef1234")
    return asked


def test_the_draft_goes_up_with_the_app_for_every_system(github, tmp_path):
    for name in release_draft.APP:
        (tmp_path / name).write_bytes(b"app")
    assert release_draft.main([str(tmp_path)]) == 0
    [created] = [args for args in github if args[:3] == ("gh", "release", "create")]
    assert {str(tmp_path / name) for name in release_draft.APP} <= set(created) and "--draft" in created


def test_there_is_no_draft_when_one_system_is_missing(github, tmp_path, capsys):
    for name in release_draft.APP[1:]:
        (tmp_path / name).write_bytes(b"app")
    assert release_draft.main([str(tmp_path)]) == 1
    assert "Bea-Setup.exe" in capsys.readouterr().err
    assert not [args for args in github if args[:3] == ("gh", "release", "create")]


def test_a_version_is_new_until_it_has_a_draft(github, monkeypatch, capsys):
    assert release_draft.main(["--is-new"]) == 0
    assert capsys.readouterr().out == "new=true\n"
    monkeypatch.setattr(release_draft, "_run", lambda *args: subprocess.CompletedProcess(args, 0, "", ""))
    assert release_draft.main(["--is-new"]) == 0
    assert capsys.readouterr().out == "new=false\n"


def test_a_github_that_does_not_answer_is_not_a_new_version(github, monkeypatch):
    monkeypatch.setattr(release_draft, "_run", lambda *args: subprocess.CompletedProcess(args, 1, "", "HTTP 502"))
    with pytest.raises(SystemExit):
        release_draft.main(["--is-new"])


def test_the_notes_open_with_the_downloads_of_that_very_version():
    _, text = release_draft.notes((2, 30, 0), "owner/repo", None, None, "abcdef1234")
    assert text.startswith("## Download Bea")
    for name in release_draft.APP:
        assert f"https://github.com/owner/repo/releases/download/bea-v2.30.0/{name}" in text
    assert release_draft.UNQUARANTINE in text
