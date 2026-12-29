"""Copies of her that were never a proper clone, and have to update all the same."""

import pytest

from src.core.update import adopt, runner
from src.core.update.runner import BLOCKED, UPDATED
from tests.test_updater import OPERATING, SOUL, commit, git, read, replace, update, world, write

__all__ = ["world"]

ENGINE = "src/core/brain.py"


@pytest.fixture
def hers(world, monkeypatch):
    upstream, clone = world
    write(upstream, "pyproject.toml", '[project]\nname = "projectbea"\nversion = "1.0.0"\n')
    # hers says so too, and without it git on windows writes CRLF
    write(upstream, ".gitattributes", "* text=auto eol=lf\n")
    commit(upstream, "she has a name")
    git(clone, "pull", "-q")
    monkeypatch.setattr(adopt, "ORIGIN", str(upstream))
    return upstream, clone


def unzipped(clone):
    adopt.discard(clone / ".git")
    assert not (clone / ".git").exists()
    return clone


def test_a_zip_updates_and_keeps_what_was_written_in_it(hers):
    upstream, clone = hers
    here = git(clone, "rev-parse", "HEAD")
    unzipped(clone)
    replace(clone, OPERATING, "She is curious.", "She is mine.")
    write(clone, "config.json", "{}")
    replace(upstream, OPERATING, "Use the speak tool.", "Use the speak tool, always.")
    write(upstream, ENGINE, "print('newer')\n")
    head = commit(upstream, "newer")

    status = runner.check(root=clone, force=True)
    assert status.supported and status.available and status.current == here
    assert "She is mine." in read(clone, OPERATING)

    report = update(clone)

    assert report.status == UPDATED, report.detail
    assert git(clone, "rev-parse", "HEAD") == head
    assert git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert "She is mine." in read(clone, OPERATING) and "tool, always." in read(clone, OPERATING)
    assert read(clone, ENGINE) == "print('newer')\n"
    assert read(clone, "config.json") == "{}"
    assert git(clone, "status", "--porcelain", "--untracked-files=no").split() == ["M", OPERATING]


def test_a_zip_of_an_older_version_is_recognised(hers):
    upstream, clone = hers
    here = git(clone, "rev-parse", "HEAD")
    unzipped(clone)
    for text in ("a", "b"):
        write(upstream, ENGINE, text)
        commit(upstream, text)

    assert runner.check(root=clone, force=True).current == here


def test_an_edited_prompt_never_hides_a_change_it_did_not_receive(hers):
    """Two commits fit an edited file equally well, and only the older one is safe."""
    upstream, clone = hers
    unzipped(clone)
    write(clone, SOUL, "# Soul\n\nShe is mine.\n")
    replace(upstream, SOUL, "She is the one we ship.", "She is better.")
    commit(upstream, "a better soul")

    report = update(clone)

    assert report.reviews, "the change upstream was dropped without a word"
    assert read(clone, SOUL) == "# Soul\n\nShe is mine.\n"


def test_code_changed_in_a_zip_is_reported_and_left_alone(hers):
    upstream, clone = hers
    unzipped(clone)
    write(clone, ENGINE, "print('patched')\n")
    write(upstream, "other.py", "x\n")
    commit(upstream, "newer")

    report = update(clone)

    assert report.status == BLOCKED and report.blocked_paths == [ENGINE]
    assert read(clone, ENGINE) == "print('patched')\n"


def test_a_zip_without_network_is_left_as_it_was_and_tried_again(hers, monkeypatch, tmp_path):
    upstream, clone = hers
    unzipped(clone)
    before = sorted(p.name for p in clone.iterdir())
    monkeypatch.setattr(adopt, "ORIGIN", str(tmp_path / "gone"))

    status = runner.check(root=clone, force=True)

    assert status.supported and status.reason
    assert sorted(p.name for p in clone.iterdir()) == before
    monkeypatch.setattr(adopt, "ORIGIN", str(upstream))
    assert not runner.check(root=clone, force=True).reason


def test_a_zip_inside_somebody_elses_repository_leaves_that_one_alone(hers, tmp_path):
    upstream, clone = hers
    unzipped(clone)
    git(tmp_path, "init", "-q")
    write(upstream, ENGINE, "newer\n")
    head = commit(upstream, "newer")

    assert update(clone).status == UPDATED
    assert git(clone, "rev-parse", "HEAD") == head
    assert not git(tmp_path, "remote")


def test_a_checkout_without_origin_gets_hers(hers):
    upstream, clone = hers
    git(clone, "remote", "remove", "origin")
    write(upstream, ENGINE, "newer\n")
    head = commit(upstream, "newer")

    assert update(clone).status == UPDATED
    assert git(clone, "rev-parse", "HEAD") == head


def test_a_clone_of_one_release_goes_on_to_the_next(hers, tmp_path):
    upstream, _ = hers
    git(upstream, "tag", "bea-v1.0.0")
    clone = tmp_path / "tagged"
    git(tmp_path, "clone", "-q", "--depth", "1", "--branch", "bea-v1.0.0", upstream.as_uri(), str(clone))
    write(upstream, ENGINE, "newer\n")
    head = commit(upstream, "newer")

    assert runner.check(root=clone, force=True).available
    assert update(clone).status == UPDATED
    assert git(clone, "rev-parse", "HEAD") == head
    assert git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "main"


def test_work_on_main_is_not_lost_to_a_detached_head(hers):
    upstream, clone = hers
    git(clone, "checkout", "-q", "--detach")
    git(clone, "checkout", "-q", "main")
    write(clone, "mine.py", "mine\n")
    mine = commit(clone, "my own")
    git(clone, "checkout", "-q", "--detach", "HEAD~1")
    write(upstream, ENGINE, "newer\n")
    commit(upstream, "newer")

    assert update(clone).status == BLOCKED
    assert git(clone, "rev-parse", "main") == mine


def test_a_lockfile_rewritten_for_a_mirror_does_not_stop_an_update(hers):
    upstream, clone = hers
    write(clone, "uv.lock", "lock = 1 # mirror\n")
    write(upstream, "uv.lock", "lock = 2\n")
    commit(upstream, "newer")

    assert update(clone, rebuild=False).status == UPDATED
    assert read(clone, "uv.lock") == "lock = 2\n"


def test_a_package_somebody_added_is_still_theirs(hers):
    upstream, clone = hers
    write(clone, "uv.lock", "lock = 1 # extra\n")
    replace(clone, "pyproject.toml", "1.0.0", "1.0.0-mine")
    write(upstream, ENGINE, "newer\n")
    commit(upstream, "newer")

    assert update(clone).status == BLOCKED
    assert read(clone, "uv.lock") == "lock = 1 # extra\n"
