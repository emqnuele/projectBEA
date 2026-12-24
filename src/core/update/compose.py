"""Every call the docker updater makes to the docker CLI, and nothing else.

Only ever the CLI, never the socket: a context, `DOCKER_HOST`, a rootless daemon
and Docker Desktop are then all the same thing to the caller. Like `gitrepo`,
this answers questions and runs commands; what to do about it is in `docker`.
"""

import json
import os
import shlex
import signal
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Callable, Dict, List, Optional, Sequence

SERVICE = "bea"
LABEL = "com.docker.compose"

# what compose finds by itself, override included, when it is told nothing
DEFAULT_FILES = {
    "compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml",
    "compose.override.yaml", "compose.override.yml",
    "docker-compose.override.yml", "docker-compose.override.yaml",
}

QUICK = 60
# a stop waits for her to save, an `up` for whatever depends on her being healthy
SLOW = 20 * 60
BUILD = 2 * 60 * 60


class DockerError(Exception):
    """A docker command that failed, carrying the last thing it printed."""


@dataclass(frozen=True)
class Container:
    id: str
    image: str
    user: str
    status: str
    health: str
    restarts: int
    labels: Dict[str, str] = field(default_factory=dict)
    env: Dict[str, str] = field(default_factory=dict)

    @property
    def up(self) -> bool:
        return self.status in ("running", "restarting", "paused")

    @property
    def project(self) -> str:
        return self.labels.get(f"{LABEL}.project", "")

    def listed(self, label: str) -> List[str]:
        return [p for p in self.labels.get(f"{LABEL}.project.{label}", "").split(",") if p]


@dataclass
class Setup:
    """How this install is started: what has to be repeated to get the same thing."""

    files: List[str] = field(default_factory=list)
    env_files: List[str] = field(default_factory=list)
    project: str = ""
    env: Dict[str, str] = field(default_factory=dict)


class Docker:
    def __init__(self, root: Path, setup: Optional[Setup] = None, log: Optional[IO[str]] = None,
                 on_line: Callable[[str], None] = lambda line: None):
        self.root = Path(root)
        self.setup = setup or Setup()
        self.log = log
        self.on_line = on_line

    # --- running it ------------------------------------------------------------

    def run(self, *args: str, timeout: int = QUICK) -> str:
        """What it printed. Raises with the reason when it did not work."""
        try:
            result = subprocess.run(
                ["docker", *args], cwd=str(self.root), env=self._environment(), timeout=timeout,
                stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                start_new_session=True)
        except FileNotFoundError as e:
            raise DockerError("docker is not installed, or not on PATH") from e
        except subprocess.TimeoutExpired as e:
            raise DockerError(f"`docker {' '.join(args[:2])}` did not answer within {timeout}s") from e
        if result.returncode != 0:
            raise DockerError(_last_line(result.stderr or result.stdout) or f"exit code {result.returncode}")
        return result.stdout.strip()

    def follow(self, *args: str, timeout: int = SLOW) -> None:
        """Runs a long one, writing down every line as it comes.

        In a session of its own: a terminal that goes away takes the processes
        attached to it along, and a build must not be one of them.
        """
        tail = ""
        with subprocess.Popen(
                ["docker", *args], cwd=str(self.root), env=self._environment(),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                text=True, encoding="utf-8", errors="replace", start_new_session=True) as process:
            late = threading.Timer(timeout, _end, [process])
            late.start()
            try:
                assert process.stdout is not None
                for line in process.stdout:
                    if self.log:
                        self.log.write(line)
                        self.log.flush()
                    if line.strip():
                        tail = line.strip()
                        self.on_line(tail)
                code = process.wait()
            except BaseException:
                _end(process)
                raise
            finally:
                expired = not late.is_alive()
                late.cancel()
        if expired and code != 0:
            raise DockerError(f"it did not finish within {timeout // 60} minutes")
        if code != 0:
            raise DockerError(tail or f"exit code {code}")

    def compose(self, *args: str) -> List[str]:
        command = ["compose", "--project-directory", str(self.root)]
        for path in self.setup.env_files:
            command += ["--env-file", path]
        for path in self.setup.files:
            command += ["-f", path]
        if self.setup.project:
            command += ["-p", self.setup.project]
        return [*command, *args]

    def command(self, *args: str) -> str:
        """The same thing, for somebody to paste."""
        values = [f"{name}={shlex.quote(value)}" for name, value in self.setup.env.items()]
        return " ".join([*values, "docker", *map(shlex.quote, self.compose(*args))])

    def _environment(self) -> Dict[str, str]:
        return {**os.environ, **self.setup.env, "BUILDKIT_PROGRESS": "plain", "COMPOSE_MENU": "false"}

    # --- reading ---------------------------------------------------------------

    def config(self) -> dict:
        return json.loads(self.run(*self.compose("config", "--format", "json")))

    def rootless(self) -> bool:
        return "name=rootless" in self.run("info", "--format", "{{json .SecurityOptions}}")

    def containers(self) -> List[Container]:
        """Hers, started by compose from this folder, whichever files and name it was given."""
        ids = self.run("ps", "-aq", "--no-trunc",
                       "--filter", f"label={LABEL}.service={SERVICE}",
                       "--filter", f"label={LABEL}.oneoff=False").split()
        here = os.path.realpath(self.root)
        found = [c for c in (self.container(i) for i in ids)
                 if c and os.path.realpath(c.labels.get(f"{LABEL}.project.working_dir", "")) == here]
        return [c for c in found if not self.setup.project or c.project == self.setup.project]

    def container(self, container_id: str) -> Optional[Container]:
        try:
            raw = json.loads(self.run("container", "inspect", container_id))[0]
        except DockerError:
            return None
        state, config = raw.get("State") or {}, raw.get("Config") or {}
        return Container(
            id=raw["Id"], image=raw.get("Image", ""), user=config.get("User") or "",
            status=state.get("Status", ""), health=(state.get("Health") or {}).get("Status", ""),
            restarts=raw.get("RestartCount", 0), labels=config.get("Labels") or {},
            env=dict(e.split("=", 1) for e in config.get("Env") or [] if "=" in e))

    def image_id(self, name: str) -> str:
        """Empty when there is no such image here."""
        try:
            return self.run("image", "inspect", "--format", "{{.Id}}", name)
        except DockerError:
            return ""

    def read_from_image(self, image: str, path: str) -> str:
        return self.run("run", "--rm", "--network", "none", "--read-only", "--entrypoint", "cat", image, path)

    def logs(self, container_id: str, lines: int = 200) -> str:
        try:
            result = subprocess.run(
                ["docker", "logs", "--tail", str(lines), container_id], env=self._environment(),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=QUICK,
                text=True, encoding="utf-8", errors="replace", start_new_session=True)
        except (OSError, subprocess.TimeoutExpired):
            return ""
        return result.stdout if result.returncode == 0 else ""


def setup_of(container: Container) -> Setup:
    """The files, name and values a running container was started with."""
    files = container.listed("config_files")
    if all(os.path.basename(f) in DEFAULT_FILES for f in files):
        files = []  # left to compose, which also picks up an override added since
    env = {}
    uid, _, gid = container.user.partition(":")
    if uid.isdigit() and gid.isdigit():
        env = {"BEA_UID": uid, "BEA_GID": gid}
    return Setup(files=files, project=container.project, env=env,
                 env_files=[f for f in container.listed("environment_file") if os.path.isfile(f)])


def _end(process: "subprocess.Popen[str]") -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except (OSError, AttributeError):
        process.terminate()


def _last_line(text: str) -> str:
    lines: Sequence[str] = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""
