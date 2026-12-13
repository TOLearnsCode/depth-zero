"""Who may operate the app: only the Mac running it.

Other devices on the Wi-Fi can open /display (it only shows verses) but not the
operator panel or its API, so nobody else can send verses, quit the app or point the
ProPresenter connection somewhere else.
"""
from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit


def _ip(value: str | None):
    try:
        ip = ipaddress.ip_address((value or "").split("%")[0])
    except ValueError:
        return None
    return ip.ipv4_mapped or ip if isinstance(ip, ipaddress.IPv6Address) else ip


def host_ok(host_header: str | None) -> bool:
    """Host header names this Mac directly: localhost, an IP literal or a .local name.
    Anything else (a public name pointed at 127.0.0.1) is a DNS-rebinding attempt."""
    if not host_header:
        return False
    try:
        name = urlsplit("//" + host_header.strip()).hostname
    except ValueError:
        return False
    if not name:
        return False
    return name == "localhost" or name.endswith(".local") or _ip(name) is not None


def is_local(client_ip: str | None, server_ip: str | None, host_header: str | None) -> bool:
    """True for a request made from this Mac itself (and addressed to it by name or IP)."""
    client = _ip(client_ip)
    if client is None or not host_ok(host_header):
        return False
    if client.is_loopback:
        return True
    server = _ip(server_ip)
    return server is not None and client == server
