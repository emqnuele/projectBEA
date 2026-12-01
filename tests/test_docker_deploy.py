"""What the shipped containers publish, trust and are allowed to do.

Read from the files themselves: no docker runs here.
"""

import re
from pathlib import Path

import pytest
import yaml

from src.web.security.policy import resolve

ROOT = Path(__file__).resolve().parents[1]
LOCAL = "docker-compose.yml"
ONLINE = "docker-compose.online.yml"


def text(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def services(name: str) -> dict:
    return yaml.safe_load(text(name))["services"]


def environment(name: str) -> dict:
    return {key: re.sub(r"\$\{BEA_DOMAIN[^}]*\}", "bea.example.com", value)
            for key, value in services(name)["bea"]["environment"].items()}


def test_compose_publishes_only_the_proxy():
    online = services(ONLINE)

    assert "ports" not in online["bea"] and "network_mode" not in online["bea"]
    assert {p.split(":")[0] for p in online["caddy"]["ports"]} == {"80", "443"}
    assert [name for name, service in online.items() if "ports" in service] == ["caddy"]


def test_local_compose_publishes_on_loopback_only():
    for service in services(LOCAL).values():
        assert all(port.startswith("127.0.0.1:") for port in service.get("ports", []))


def test_the_proxy_is_the_only_address_she_believes():
    composed = yaml.safe_load(text(ONLINE))
    online = composed["services"]
    caddy = online["caddy"]["networks"]["proxy"]["ipv4_address"]
    bea = online["bea"]["networks"]["proxy"]["ipv4_address"]

    policy = resolve({}, environment(ONLINE), "0.0.0.0", 8000)

    assert caddy != bea
    assert policy.trusts(caddy) and not policy.trusts(bea)
    assert composed["networks"]["proxy"]["internal"] is True
    assert set(online["caddy"]["networks"]) & set(online["bea"]["networks"]) == {"proxy"}


def test_the_online_settings_ask_for_sign_in_over_https():
    env = environment(ONLINE)

    policy = resolve({}, env, "0.0.0.0", 8000)

    assert policy.auth_required and policy.https and not policy.remote_update
    assert "BEA_ALLOW_PLAIN_HTTP" not in env
    assert env["BEA_OWNER_PASSWORD_FILE"] == "/run/secrets/owner_password"
    assert "owner_password" in services(ONLINE)["bea"]["secrets"]


def test_the_local_settings_ask_for_sign_in():
    policy = resolve({}, environment(LOCAL), "0.0.0.0", 8000)

    assert policy.auth_required and not policy.remote_update


@pytest.mark.parametrize("name", [LOCAL, ONLINE])
def test_every_container_is_locked_down(name):
    for service in services(name).values():
        assert service["read_only"] is True
        assert service["cap_drop"] == ["ALL"]
        assert "no-new-privileges:true" in service["security_opt"]
        assert set(service.get("cap_add", [])) <= {"NET_BIND_SERVICE"}
        assert not service.get("privileged")
        assert not any("docker.sock" in volume for volume in service.get("volumes", []))


def test_every_image_is_pinned_to_a_digest():
    dockerfile = text("Dockerfile")
    stages = set(re.findall(r"^FROM \S+ AS (\S+)$", dockerfile, re.M))
    bases = re.findall(r"^FROM (\S+)", dockerfile, re.M)

    assert all("@sha256:" in base for base in bases if base not in stages)
    assert "@sha256:" in services(ONLINE)["caddy"]["image"]


def test_the_image_runs_as_an_ordinary_user_and_reports_its_health():
    runtime = text("Dockerfile").split("# --- 4. the runtime")[1]

    assert "USER 1000:1000" in runtime
    assert "HEALTHCHECK" in runtime and "/health" in runtime
    assert 'ENTRYPOINT ["bea"]' in runtime


@pytest.mark.parametrize("line", ["**/.env", "config.json", "state/", "secrets/", "data/*"])
def test_keys_and_memory_stay_out_of_the_image(line):
    assert line in text(".dockerignore").splitlines()


@pytest.mark.parametrize("line", ["/state/", "/secrets/", "data/auth/"])
def test_keys_stay_out_of_the_repository(line):
    assert line in text(".gitignore").splitlines()
