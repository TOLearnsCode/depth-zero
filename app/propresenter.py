"""ProPresenter 7 network API output (7.9+; enable in Settings > Network > Enable Network).

Two modes:
  * "message": triggers a ProPresenter Message (create one called "Scripture" whose
    text uses the tokens {Text} and {Reference}). Shows on audience screens using the
    message's theme/look.
  * "stage": puts the verse in the stage-display message (confidence monitor only).

Endpoints used (ProPresenter OpenAPI, /v1; spec: https://openapi.propresenter.com/):
    GET    /version
    GET    /v1/themes                 (setup: pick the look for the Scripture message)
    GET    /v1/messages, POST /v1/messages, PUT /v1/message/{id}   (setup: create/update it)
    GET    /v1/look/current           (setup: warn if the Messages layer is hidden)
    POST   /v1/message/{id}/trigger   body: [{"name": token, "text": {"text": ...}}]
    GET    /v1/message/{id}/clear
    PUT    /v1/stage/message          body: "text"
    DELETE /v1/stage/message

Check them against your version's API docs (http://<host>:<port>/v1/doc) before the
first live service.
"""
from __future__ import annotations

from urllib.parse import quote

import httpx


# The network port is chosen in ProPresenter > Settings > Network; these are the common ones.
COMMON_PORTS = (1025, 50000, 50001, 1024)
MESSAGE_NAME = "Scripture"


async def find_port(host: str, ports=COMMON_PORTS, timeout: float = 0.8, transport=None) -> int | None:
    """First port on `host` where ProPresenter answers GET /version, else None."""
    for port in ports:
        try:
            async with httpx.AsyncClient(base_url=f"http://{host}:{port}", timeout=timeout,
                                         transport=transport) as c:
                r = await c.get("/version")
                if r.status_code == 200:
                    return port
        except httpx.HTTPError:
            continue
    return None


def _flatten_themes(groups) -> list[dict]:
    """GET /v1/themes returns nested groups; flatten to [{uuid, name, index}]."""
    out: list[dict] = []
    for g in groups or []:
        for t in g.get("themes") or []:
            out.append(t["id"])
        out += _flatten_themes(g.get("groups"))
    return out


class ProPresenter:
    version = 7

    def __init__(self, host: str, port: int, mode: str = "message", message_id: str = "Scripture",
                 text_token: str = "Text", reference_token: str = "Reference", timeout: float = 2.0,
                 transport=None):
        self.base = f"http://{host}:{port}"
        self.mode = mode
        self.message_id = message_id
        self.text_token = text_token
        self.reference_token = reference_token
        self.client = httpx.AsyncClient(base_url=self.base, timeout=timeout, transport=transport)

    @classmethod
    def from_settings(cls, s) -> "ProPresenter":
        return cls(s.propresenter_host, s.propresenter_port, s.propresenter_mode,
                   s.propresenter_message_id, s.propresenter_text_token,
                   s.propresenter_reference_token)

    async def status(self) -> dict:
        try:
            r = await self.client.get("/version")
            r.raise_for_status()
            return {"connected": True, **r.json()}
        except Exception as e:  # noqa: BLE001 - report any failure to the operator
            return {"connected": False, "error": str(e)}

    # ------------------------------------------------------------- setup

    async def themes(self) -> list[dict]:
        r = await self.client.get("/v1/themes")
        r.raise_for_status()
        data = r.json()
        return _flatten_themes(data if isinstance(data, list) else [data])

    async def messages_visible(self) -> bool | None:
        """False if the current Look hides the Messages layer on every screen (verses won't
        show); None if ProPresenter didn't say."""
        try:
            r = await self.client.get("/v1/look/current")
            r.raise_for_status()
            screens = r.json().get("screens") or []
        except (httpx.HTTPError, ValueError):
            return None
        return any(s.get("messages") for s in screens) if screens else None

    async def ensure_message(self, theme: dict) -> str:
        """Create the Scripture message on `theme` ({uuid, name, index}), or point the
        existing one at it. Returns "created" or "updated"."""
        body = {
            "id": {"uuid": "", "name": MESSAGE_NAME, "index": 0},
            "message": f"{{{self.text_token}}}\n{{{self.reference_token}}}",
            "tokens": [{"name": self.text_token, "text": {"text": ""}},
                       {"name": self.reference_token, "text": {"text": ""}}],
            "theme": theme,
            "visible_on_network": True,
            "is_active": False,
        }
        r = await self.client.get("/v1/messages")
        r.raise_for_status()
        existing = next((m for m in r.json() or [] if m.get("id", {}).get("name") == MESSAGE_NAME), None)
        if existing:
            body["id"] = existing["id"]
            r = await self.client.put(f"/v1/message/{quote(existing['id']['uuid'])}", json=body)
            r.raise_for_status()
            result = "updated"
        else:
            r = await self.client.post("/v1/messages", json=body)
            r.raise_for_status()
            result = "created"
        self.message_id = MESSAGE_NAME
        return result

    # ------------------------------------------------------------- output

    async def show(self, reference: str, text: str) -> None:
        if self.mode == "stage":
            r = await self.client.put("/v1/stage/message", json=f"{text}\n— {reference}")
        else:
            body = [
                {"name": self.text_token, "text": {"text": text}},
                {"name": self.reference_token, "text": {"text": reference}},
            ]
            r = await self.client.post(f"/v1/message/{quote(self.message_id)}/trigger", json=body)
        r.raise_for_status()

    async def clear(self) -> None:
        if self.mode == "stage":
            r = await self.client.delete("/v1/stage/message")
        else:
            r = await self.client.get(f"/v1/message/{quote(self.message_id)}/clear")
        r.raise_for_status()

    async def aclose(self) -> None:
        await self.client.aclose()
