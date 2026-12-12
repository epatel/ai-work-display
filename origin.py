"""Which requests the server answers. It has no login, so it refuses other websites and
host names it does not know."""

from __future__ import annotations

import ipaddress
import socket
import urllib.parse

from aiohttp import web


def own_hosts(extra=()) -> set[str]:
    """Names this server answers to, besides IP addresses (see known_host)."""
    machine = socket.gethostname().lower().removesuffix(".local")
    return {"localhost", machine, f"{machine}.local", *(h.lower() for h in extra)}


def known_host(host: str, names: set[str]) -> bool:
    """Whether a Host header names this server. Another website can point its own domain
    at 127.0.0.1 (DNS rebinding) and then counts as the same origin; it cannot do that
    with an IP address or with one of our names."""
    try:
        name = urllib.parse.urlsplit(f"//{host}").hostname or ""
    except ValueError:
        return False
    if name in names:
        return True
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def from_other_site(request) -> bool:
    """Whether a browser sent this request for another site. awd and curl send neither
    header. Sec-Fetch-Site covers requests without an Origin, such as an image tag;
    following a link to the page itself is fine."""
    origin = request.headers.get("Origin")
    if origin is not None and origin.lower().partition("://")[2] != request.host.lower():
        return True
    if request.headers.get("Sec-Fetch-Site", "none") in {"none", "same-origin"}:
        return False
    return request.path != "/" or request.headers.get("Sec-Fetch-Dest") != "document"


@web.middleware
async def site_guard(request, handler):
    """There is no login, so keep other websites in the person's browser out: they could
    otherwise read the agents' work and send the agents messages."""
    if not known_host(request.headers.get("Host", "localhost"), request.app["hosts"]):
        error = "unknown host name; to use it, start the server with --allow-host NAME"
    elif from_other_site(request):
        error = "requests from other websites are refused"
    else:
        return await handler(request)
    return web.json_response({"error": error}, status=403)
