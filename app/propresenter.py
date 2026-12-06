"""ProPresenter 7 network API output (7.9+; enable in Settings > Network > Enable Network).

Two modes:
  * "message": triggers a ProPresenter Message (create one called "Scripture" whose
    text uses the tokens {Text} and {Reference}). Shows on audience screens using the
    message's theme/look.
  * "stage": puts the verse in the stage-display message (confidence monitor only).

Endpoints used (ProPresenter OpenAPI, /v1):
    GET    /version
    POST   /v1/message/{id}/trigger   body: [{"name": token, "text": {"text": ...}}]
    GET    /v1/message/{id}/clear
    PUT    /v1/stage/message          body: "text"
    DELETE /v1/stage/message

Check them against your version's API docs (http://<host>:<port>/v1/doc) before the
first live service.
"""
from __future__ import annotations

import logging
from urllib.parse import quote

import httpx

log = logging.getLogger(__name__)


class ProPresenter:
    def __init__(self, host: str, port: int, mode: str = "message", message_id: str = "Scripture",
                 text_token: str = "Text", reference_token: str = "Reference", timeout: float = 2.0):
        self.base = f"http://{host}:{port}"
        self.mode = mode
        self.message_id = message_id
        self.text_token = text_token
        self.reference_token = reference_token
        self.client = httpx.AsyncClient(base_url=self.base, timeout=timeout)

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
