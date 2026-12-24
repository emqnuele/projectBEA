"""Every javascript part of her gets installed, not only the visible one.

The dashboard is the obvious one — a missing dashboard announces itself. Her
discord voice is a node program too, and nothing installed it: the toggle in the
UI turned on a bot whose packages had never been fetched, and it went on looking
enabled while never coming online.
"""

from pathlib import Path

import pytest

from src.setup import node, toolchain


def test_the_discord_bot_is_one_of_the_projects():
    assert "discord bot" in {p.name for p in node.PROJECTS}


def test_every_project_points_at_a_real_package_json():
    for project in node.PROJECTS:
        assert (Path(project.path) / "package.json").is_file(), project.name


def test_only_the_dashboard_needs_building():
    """The bot is run from source; there is nothing to bundle."""
    builds = {p.name for p in node.PROJECTS if p.builds}
    assert builds == {"dashboard"}


@pytest.fixture
def npm(monkeypatch):
    """A machine with node on it and nothing published to download."""
    ran = []

    def record(project, args, root=None):
        ran.append((project.name, args))
        return True, ""

    monkeypatch.setattr(node.dashboard, "current", lambda root=None: False)
    monkeypatch.setattr(node.dashboard, "download", lambda root=None: (False, "nothing published"))
    monkeypatch.setattr(node.toolchain, "fetch_node", lambda: (True, ""))
    monkeypatch.setattr(node, "run", record)
    return ran


def test_all_of_them_are_installed(npm):
    assert node.install_all() == 0
    assert ("discord bot", ["ci", "--no-audit", "--no-fund"]) in npm
    assert ("dashboard", ["run", "build"]) in npm


def test_a_dashboard_that_was_published_needs_no_node(npm, monkeypatch):
    monkeypatch.setattr(node.dashboard, "download", lambda root=None: (True, ""))
    monkeypatch.setattr(node.toolchain, "fetch_node", lambda: pytest.fail("nothing to run it for"))
    assert node.install(node.named("dashboard")) == (True, "")
    assert npm == []


def test_a_dashboard_already_current_is_not_fetched_again(npm, monkeypatch):
    monkeypatch.setattr(node.dashboard, "current", lambda root=None: True)
    monkeypatch.setattr(node.dashboard, "download", lambda root=None: pytest.fail("it is here already"))
    assert node.install(node.named("dashboard")) == (True, "")


def test_a_node_that_cannot_be_had_says_why(npm, monkeypatch, caplog):
    monkeypatch.setattr(node.toolchain, "fetch_node",
                        lambda: (False, "Get it from https://nodejs.org"))
    with caplog.at_level("ERROR", logger="bea.setup.node"):
        assert node.install_all() == 1
    assert "nodejs.org" in caplog.text


def test_one_project_failing_does_not_hide_the_others(npm, monkeypatch):
    ran = []

    def record(project, args, root=None):
        ran.append(project.name)
        return project.name != "dashboard", "npm exploded"

    monkeypatch.setattr(node, "run", record)

    assert node.install_all() == 1
    assert "discord bot" in ran


@pytest.mark.parametrize("project", node.PROJECTS, ids=lambda p: p.name)
def test_a_project_knows_whether_it_has_been_installed(project, tmp_path):
    assert not project.installed(tmp_path)
    (tmp_path / project.path / "node_modules").mkdir(parents=True)
    assert project.installed(tmp_path)


# --- the node she runs on ----------------------------------------------------


@pytest.fixture
def machine(monkeypatch, tmp_path):
    """A computer whose node and npm are whatever the test says they are."""
    found = {}
    monkeypatch.setattr(toolchain, "ROOT", tmp_path)
    monkeypatch.setattr(toolchain.shutil, "which", lambda name: found.get(name))
    monkeypatch.setattr(toolchain, "_version", lambda program, stamp: found.get(f"{program} is", ()))
    return found


def give_her_one(root: Path, monkeypatch=None) -> str:
    package = toolchain.home(root) / "nodejs_wheel"
    program = package / ("node.exe" if toolchain.os.name == "nt" else "bin/node")
    for path in (program, package / "lib/node_modules/npm/bin/npm-cli.js"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    return str(program)


def test_npm_is_run_under_the_name_this_machine_gave_it(machine):
    """On windows npm is `npm.cmd`, and subprocess will not find it by the
    bare name — every npm step failed saying npm was not installed."""
    machine.update({"node": r"C:\nodejs\node.exe", "npm": r"C:\nodejs\npm.cmd",
                    r"C:\nodejs\node.exe is": (22, 12)})
    assert toolchain.npm() == [r"C:\nodejs\npm.cmd"]


def test_a_machine_without_node_gets_one_of_her_own(machine, tmp_path, monkeypatch):
    asked = []

    def uv(args, **kwargs):
        asked.append(args)
        machine[f"{give_her_one(tmp_path)} is"] = (24, 19)
        return toolchain.subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(toolchain, "uv", lambda: "/usr/bin/uv")
    monkeypatch.setattr(toolchain.subprocess, "run", uv)

    assert toolchain.fetch_node() == (True, "")
    assert toolchain.NODE_PACKAGE in asked[0] and str(toolchain.home()) in asked[0]
    assert toolchain.node() and "tools" in toolchain.node()
    assert toolchain.fetch_node() == (True, "") and len(asked) == 1, "it was downloaded twice"


def test_a_node_too_old_for_her_gives_way_to_her_own(machine, tmp_path):
    machine.update({"node": "/usr/bin/node", "npm": "/usr/bin/npm", "/usr/bin/node is": (18, 19)})
    assert toolchain.node() == "/usr/bin/node", "an old one is better than none"
    assert not toolchain.ready()
    own = give_her_one(tmp_path)
    machine[f"{own} is"] = (24, 19)
    assert toolchain.node() == own
    assert toolchain.npm()[0] == own


def test_what_npm_runs_finds_the_same_node(machine, tmp_path):
    own = give_her_one(tmp_path)
    assert toolchain.environment()["PATH"].startswith(str(Path(own).parent))


def test_a_download_that_fails_is_reported_rather_than_raised(machine, monkeypatch):
    monkeypatch.setattr(toolchain, "uv", lambda: "/usr/bin/uv")
    monkeypatch.setattr(toolchain.subprocess, "run", lambda args, **kw:
                        toolchain.subprocess.CompletedProcess(args, 2, "", "error: no route to host"))
    ok, why = toolchain.fetch_node()
    assert not ok and "no route to host" in why


def test_a_missing_npm_is_reported_rather_than_raised(machine):
    ok, detail = node.run(node.PROJECTS[0], ["install"])
    assert not ok
    assert "npm is not installed" in detail
