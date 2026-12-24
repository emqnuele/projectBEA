"""The dashboard comes ready to open, and only ever the one these sources make."""

import io
import zipfile

import pytest

from src.setup import dashboard


@pytest.fixture
def install(tmp_path):
    """The sources of a dashboard, and no build of it."""
    source = tmp_path / dashboard.SOURCE
    (source / "src").mkdir(parents=True)
    (source / "src" / "main.jsx").write_bytes(b"one\ntwo\n")
    (source / "index.html").write_bytes(b"<html></html>\n")
    (source / "test").mkdir()
    (source / "test" / "a.test.js").write_bytes(b"test\n")
    return tmp_path


def archive(**files):
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as packed:
        for name, text in files.items():
            packed.writestr(name, text)
    return held.getvalue()


def publish(monkeypatch, content):
    asked = []

    def answer(url):
        asked.append(url)
        if isinstance(content, Exception):
            raise content
        return content

    monkeypatch.setattr(dashboard, "_download", answer)
    return asked


def test_the_build_of_these_sources_is_the_one_asked_for(install, monkeypatch):
    asked = publish(monkeypatch, archive(**{"index.html": "page", "assets/a.js": "code"}))
    assert not dashboard.built(install)

    assert dashboard.download(install) == (True, "")

    assert dashboard.fingerprint(install) in asked[0]
    assert dashboard.current(install)
    assert (install / dashboard.SOURCE / "dist/assets/a.js").read_text() == "code"


def test_a_dashboard_somebody_changed_is_not_ours_to_replace(install):
    before = dashboard.fingerprint(install)
    (install / dashboard.SOURCE / "src/main.jsx").write_text("mine")
    assert dashboard.fingerprint(install) != before


def test_line_endings_and_tests_do_not_make_another_dashboard(install):
    """A windows checkout writes CRLF; the published build has to fit it too."""
    before = dashboard.fingerprint(install)
    (install / dashboard.SOURCE / "src/main.jsx").write_bytes(b"one\r\ntwo\r\n")
    (install / dashboard.SOURCE / "test/a.test.js").write_text("another")
    assert dashboard.fingerprint(install) == before


def test_a_new_version_takes_the_files_of_the_old_one_away(install, monkeypatch):
    publish(monkeypatch, archive(**{"index.html": "one", "assets/old.js": "old"}))
    dashboard.download(install)
    (install / dashboard.SOURCE / "src/main.jsx").write_text("newer")
    assert not dashboard.current(install), "the pages on disk are not the ones in the sources"

    publish(monkeypatch, archive(**{"index.html": "two", "assets/new.js": "new"}))
    dashboard.download(install)

    dist = install / dashboard.SOURCE / "dist"
    assert sorted(p.name for p in (dist / "assets").iterdir()) == ["new.js"]
    assert (dist / "index.html").read_text() == "two"


@pytest.mark.parametrize("content", [
    ConnectionError("no route to host"),
    b"not a zip",
    archive(**{"readme.txt": "no page in here"}),
    archive(**{"index.html": "page", "../../outside.py": "never"}),
], ids=["offline", "garbage", "no page", "leaves its folder"])
def test_a_download_that_is_no_use_leaves_what_was_there(install, monkeypatch, content):
    dist = install / dashboard.SOURCE / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("the old one")
    publish(monkeypatch, content)

    ok, why = dashboard.download(install)

    assert not ok and why
    assert (dist / "index.html").read_text() == "the old one"
    assert not list(install.rglob("outside.py"))
    assert [p.name for p in (install / dashboard.SOURCE).glob(".dist-*")] == []


def test_what_is_packed_is_what_is_downloaded(install, tmp_path, monkeypatch):
    dist = install / dashboard.SOURCE / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("page")
    (dist / "assets/a.js").write_text("code")
    packed = dashboard.pack(tmp_path / "out", install)
    assert packed.stem == dashboard.fingerprint(install)

    dashboard.shutil.rmtree(dist)
    publish(monkeypatch, packed.read_bytes())
    assert dashboard.download(install)[0]
    assert (dist / "assets/a.js").read_text() == "code"
