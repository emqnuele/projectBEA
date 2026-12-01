"""How the web server is exposed, decided once at start from the bind and the config.

Never from a request: behind a proxy every request comes from the proxy, so a
client address says nothing about whether this server can be reached from
outside. Everything that refuses to start does it here, before any model is
loaded.
"""

import ipaddress
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional, Sequence, Tuple, Union
from urllib.parse import urlsplit

AUTH_MODES = ("auto", "on", "off")
LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
# the vite dev server, an allowed origin only while there is no sign-in
DEV_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")
FORWARDING_HEADERS = ("forwarded", "x-forwarded-for", "x-forwarded-host",
                      "x-forwarded-proto", "x-real-ip")

Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]


class StartupRefused(Exception):
    """The server will not start like this, with the reason in words."""


def _address(host: str):
    try:
        ip = ipaddress.ip_address(host.strip("[]").split("%", 1)[0])
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    ip = _address(host)
    return ip is not None and ip.is_loopback


def host_name(header: str) -> Optional[str]:
    """The name in a `Host` header without its port, or None when it is malformed."""
    if header.startswith("["):
        name, closed, rest = header[1:].partition("]")
        if not closed or (rest and not (rest[0] == ":" and rest[1:].isdigit())):
            return None
    else:
        name, colon, port = header.partition(":")
        if colon and not port.isdigit():
            return None
    return name.lower().rstrip(".") or None


def _origin(scheme: str, name: str, port: Optional[int]) -> str:
    # a browser leaves the scheme's own port out of the Origin it sends
    default = 443 if scheme == "https" else 80
    shown = f"[{name}]" if ":" in name else name
    return f"{scheme}://{shown}" if port in (None, default) else f"{scheme}://{shown}:{port}"


@dataclass(frozen=True)
class ServerPolicy:
    """The defaults are the closed ones: signed in, and treated as reachable."""

    auth_required: bool = True
    # nothing but this machine can reach her
    local_only: bool = False
    bind: str = "127.0.0.1"
    port: int = 8000
    public_url: str = ""
    trusted_proxies: Tuple[Network, ...] = ()
    allowed_hosts: frozenset = frozenset()
    # whether the update button may run code on this machine while sign-in is on
    remote_update: bool = False
    extra_origins: Tuple[str, ...] = ()
    warnings: Tuple[str, ...] = ()

    @property
    def exposed(self) -> bool:
        """Reachable from elsewhere: sign-in is on and the stricter rules apply."""
        return self.auth_required and not self.local_only

    @property
    def https(self) -> bool:
        return self.public_url.startswith("https://")

    @property
    def public_host(self) -> str:
        return (urlsplit(self.public_url).hostname or "") if self.public_url else ""

    @property
    def public_origin(self) -> str:
        if not self.public_url:
            return ""
        parts = urlsplit(self.public_url)
        return _origin(parts.scheme, parts.hostname or "", parts.port)

    def host_allowed(self, header: str) -> bool:
        name = host_name(header)
        if name is None:
            return False
        if name in LOOPBACK_NAMES or name in self.allowed_hosts or name == self.public_host:
            return True
        # rebinding needs a name: an address typed as an address cannot be rebound
        return not is_loopback(self.bind) and _address(name) is not None

    def origins(self) -> Tuple[str, ...]:
        """The closed list handed to CORS."""
        if self.exposed:
            return (self.public_origin,) if self.public_url else self.extra_origins
        local = tuple(_origin("http", name, self.port) for name in ("localhost", "127.0.0.1", "::1"))
        return local + DEV_ORIGINS + self.extra_origins

    def origin_allowed(self, origin: str, host: str) -> bool:
        """`host` is the request's `Host` header, already checked by `host_allowed`."""
        if origin in self.origins():
            return True
        if self.exposed and self.public_url:
            return False
        return origin.lower() == f"http://{host}".lower()

    def trusts(self, address: str) -> bool:
        ip = _address(address)
        return ip is not None and any(ip in network for network in self.trusted_proxies)

    def client_address(self, peer: str, forwarded_for: Iterable[str]) -> str:
        """Who is asking. `X-Forwarded-For` is read only when a trusted proxy sent it."""
        if not self.trusts(peer):
            return peer
        hops = [hop.strip() for value in forwarded_for for hop in value.split(",") if hop.strip()]
        client = peer
        for hop in reversed(hops):
            if _address(hop) is None:
                break
            client = hop
            if not self.trusts(hop):
                break
        return client


def _listed(env: Mapping[str, str], name: str, configured: Any) -> Sequence[str]:
    raw = env.get(name, "").strip()
    if raw:
        return [item.strip() for item in raw.split(",") if item.strip()]
    if configured in (None, ""):
        return []
    if not isinstance(configured, list):
        raise StartupRefused(f"server.{name[4:].lower()} in config.json must be a list.")
    return [str(item).strip() for item in configured if str(item).strip()]


def _public_url(raw: str) -> str:
    if not raw:
        return ""
    refused = StartupRefused(
        f"The public URL {raw!r} is not usable: give scheme and host only, "
        "for example https://bea.example.com")
    try:
        parts = urlsplit(raw)
        parts.port  # noqa: B018 - reading it is what validates it
    except ValueError as e:
        raise refused from e
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username
            or parts.password or parts.path not in ("", "/") or parts.query or parts.fragment):
        raise refused
    return f"{parts.scheme}://{parts.netloc.lower()}"


def resolve(block: Mapping[str, Any], env: Mapping[str, str], host: str, port: int,
            config_unreadable: bool = False) -> ServerPolicy:
    """The policy for serving on `host`, from the `server` block with the environment over it."""
    mode = (env.get("BEA_AUTH", "").strip() or str(block.get("auth") or "auto")).lower()
    if mode not in AUTH_MODES:
        raise StartupRefused(f"Unknown auth mode {mode!r}: use auto, on or off.")
    public_url = _public_url(
        env.get("BEA_PUBLIC_URL", "").strip() or str(block.get("public_url") or "").strip())

    networks = []
    for item in _listed(env, "BEA_TRUSTED_PROXIES", block.get("trusted_proxies")):
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError as e:
            raise StartupRefused(f"{item!r} is not an address or network of a trusted proxy.") from e
    names = frozenset(
        name.lower().strip("[]").rstrip(".")
        for name in _listed(env, "BEA_ALLOWED_HOSTS", block.get("allowed_hosts")))

    beyond = not is_loopback(host)
    if mode == "off" and (beyond or public_url):
        why = f"it binds {host!r}" if beyond else f"a public URL is set ({public_url})"
        raise StartupRefused(
            f"Sign-in is off but {why}: anyone who can reach her would control her. "
            "Set the auth mode to auto, or bind 127.0.0.1 with no public URL.")
    required = mode != "off"
    exposed = mode == "on" or (required and bool(beyond or public_url or config_unreadable))

    plain = env.get("BEA_ALLOW_PLAIN_HTTP", "").strip()
    if plain not in ("", "0", "1"):
        raise StartupRefused("BEA_ALLOW_PLAIN_HTTP takes 1 or nothing.")
    warnings = []
    https = public_url.startswith("https://")
    public_name = urlsplit(public_url).hostname or ""
    in_clear = exposed and not https and (beyond or bool(public_url and not is_loopback(public_name)))
    if in_clear:
        if plain != "1":
            raise StartupRefused(
                "Refusing to start: the password and the session would cross the network "
                "in clear. Put an https reverse proxy in front and set BEA_PUBLIC_URL to its "
                "https address, or set BEA_ALLOW_PLAIN_HTTP=1 if you accept that.")
        warnings.append(
            "PLAIN HTTP IS ALLOWED: anyone on the network path can read the password and "
            "take over the session.")
    elif exposed and https and beyond:
        warnings.append(
            f"Bound to {host!r} with an https public URL: whatever reaches port {port} "
            "directly speaks plain http. Publish only the proxy.")

    extra = tuple(o.strip().rstrip("/") for o in env.get("BEA_ALLOWED_ORIGINS", "").split(",")
                  if o.strip())
    if exposed and public_url and extra:
        warnings.append("BEA_ALLOWED_ORIGINS is ignored: with a public URL it is the only origin.")
        extra = ()
    if exposed and any(not origin.startswith("https://") for origin in extra):
        raise StartupRefused("While she is exposed, BEA_ALLOWED_ORIGINS entries must be https.")

    remote = env.get("BEA_ALLOW_REMOTE_UPDATE", "").strip()
    if remote not in ("", "0", "1"):
        raise StartupRefused("BEA_ALLOW_REMOTE_UPDATE takes 1 or nothing.")

    return ServerPolicy(
        auth_required=required, local_only=not exposed, remote_update=remote == "1",
        bind=host, port=int(port), public_url=public_url,
        trusted_proxies=tuple(networks), allowed_hosts=names, extra_origins=extra,
        warnings=tuple(warnings),
    )
