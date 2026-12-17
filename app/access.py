"""Who may operate the app: only the Mac running it.

Other devices on the Wi-Fi can open /display (it only shows verses) but not the
operator panel or its API, so nobody else can send verses, quit the app or point the
ProPresenter connection somewhere else.
"""
from __future__ import annotations

import functools
import ipaddress
import socket
import subprocess
from urllib.parse import urlsplit


@functools.lru_cache(maxsize=1)
def own_names() -> frozenset[str]:
    """This Mac's own Bonjour names ("church-imac.local"). Only these .local names count:
    any other .local name could be spoofed on the network to point at 127.0.0.1."""
    names = set()
    try:
        out = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True,
                             text=True, timeout=2).stdout.strip()
        if out:
            names.add(out.lower() + ".local")
    except (OSError, subprocess.SubprocessError):
        pass
    host = socket.gethostname().lower()
    if host:
        names.add(host if host.endswith(".local") else host.split(".")[0] + ".local")
    return frozenset(names)


def _ip(value: str | None):
    try:
        ip = ipaddress.ip_address((value or "").split("%")[0])
    except ValueError:
        return None
    return ip.ipv4_mapped or ip if isinstance(ip, ipaddress.IPv6Address) else ip


def host_ok(host_header: str | None) -> bool:
    """Host header names this Mac directly: localhost, an IP literal or this Mac's own
    .local name. Anything else (a name pointed at 127.0.0.1) is a DNS-rebinding attempt."""
    if not host_header:
        return False
    try:
        name = urlsplit("//" + host_header.strip()).hostname
    except ValueError:
        return False
    if not name:
        return False
    return name == "localhost" or name.lower() in own_names() or _ip(name) is not None


def origin_ok(origin: str | None, host_header: str | None) -> bool:
    """A browser request either has no Origin (not cross-site) or comes from this app's own
    page. Stops a website open on this Mac from POSTing to localhost or opening the
    operator WebSocket (browsers don't apply CORS to WebSockets or simple POSTs)."""
    if origin is None:
        return True
    try:
        netloc = urlsplit(origin.strip()).netloc
    except ValueError:
        return False
    return bool(netloc) and bool(host_header) and netloc.lower() == host_header.strip().lower()


def is_local(client_ip: str | None, server_ip: str | None, host_header: str | None) -> bool:
    """True for a request made from this Mac itself (and addressed to it by name or IP)."""
    client = _ip(client_ip)
    if client is None or not host_ok(host_header):
        return False
    if client.is_loopback:
        return True
    server = _ip(server_ip)
    return server is not None and client == server
