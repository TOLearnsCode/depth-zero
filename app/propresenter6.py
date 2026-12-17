"""ProPresenter 6 "Remote" output (a WebSocket, unofficial community protocol).

Setup is done once, by hand, in ProPresenter 6:
  * Preferences > Network: tick Enable Network, tick Allow Remote Control (or similar), set a
    Control password, note the port.
  * Make a Message named "Scripture" whose text uses ${Verse} and ${Reference}, styled like the
    Bible slides.

Protocol (github.com/jeffmikels/ProPresenter-API, Pro6.md; not official, so we code defensively):
    ws://HOST:PORT/remote
    -> {"action":"authenticate","protocol":"600","password":"..."}
    <- {"controller":1,"authenticated":1,"error":"","action":"authenticate"}
    -> {"action":"messageRequest"}
    <- {"action":"messageRequest","messages":[{"messageTitle":"Scripture",
                                               "messageComponents":["${Verse}","${Reference}"]}]}
    -> {"action":"messageSend","messageIndex":0,"messageKeys":[...],"messageValues":[...]}
    -> {"action":"messageHide","messageIndex":0}
Some actions get no reply, so nothing here waits forever.

Same async interface as app.propresenter.ProPresenter (status/show/clear/aclose), so the
server doesn't care which version it talks to.
"""
from __future__ import annotations

import asyncio
import json
import re

import websockets
from websockets.exceptions import WebSocketException

MESSAGE_NAME = "Scripture"
PROTOCOL = "600"
VERSE_TOKENS = ("verse", "text", "scripture", "message")
REFERENCE_TOKENS = ("reference", "ref")
FALLBACK_TOKENS = ("verse", "text", "scripture")
_TOKEN = re.compile(r"\$\{([^}]*)\}")


class PP6Error(Exception):
    """A problem in words an operator can act on."""


class PP6Unreachable(PP6Error):
    pass


class PP6AuthError(PP6Error):
    pass


class PP6NoMessage(PP6Error):
    pass


def _truthy(v) -> bool:
    return str(v).strip().lower() in ("1", "true", "yes")


def tokens_of(components) -> list[str]:
    """Names inside ${...} in a message's messageComponents (any odd shape gives [])."""
    out: list[str] = []
    for c in components if isinstance(components, list) else []:
        for name in _TOKEN.findall(c) if isinstance(c, str) else []:
            if name.strip() and name.strip() not in out:
                out.append(name.strip())
    return out


def pick_message(messages, title: str = MESSAGE_NAME) -> dict | None:
    """The message called `title` (any case), else the first with a Verse/Text/Scripture
    token. Returns {"index", "title", "tokens"} or None. Index is the list position."""
    found = []
    for i, m in enumerate(messages if isinstance(messages, list) else []):
        if isinstance(m, dict):
            found.append({"index": i, "title": str(m.get("messageTitle", "")),
                          "tokens": tokens_of(m.get("messageComponents"))})
    for m in found:
        if m["title"].strip().lower() == title.lower():
            return m
    for m in found:
        if any(t.lower() in FALLBACK_TOKENS for t in m["tokens"]):
            return m
    return None


def map_tokens(tokens: list[str], reference: str, text: str) -> tuple[list[str], list[str]]:
    """(messageKeys, messageValues) for these message tokens."""
    if len(tokens) == 1:
        return tokens, [f"{text} — {reference}"]
    keys, values = [], []
    for t in tokens:
        if t.lower() in VERSE_TOKENS:
            keys.append(t), values.append(text)
        elif t.lower() in REFERENCE_TOKENS:
            keys.append(t), values.append(reference)
    if not any(k.lower() in VERSE_TOKENS for k in keys):
        raise PP6NoMessage("The Scripture message has no ${Verse} to put the verse in. "
                           "Edit it in ProPresenter 6 so it contains ${Verse} and ${Reference}.")
    return keys, values


class ProPresenter6:
    version = 6

    def __init__(self, host: str, port: int, password: str = "", timeout: float = 3.0,
                 open_timeout: float | None = None, title: str = MESSAGE_NAME):
        self.host, self.port, self._password = host, port, password or ""
        self.timeout = timeout
        self.open_timeout = open_timeout if open_timeout is not None else timeout
        self.title = title
        self._ws = None
        self._index: int | None = None  # message last shown, for clear()
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------ connection

    @property
    def where(self) -> str:
        return f"{self.host}:{self.port}"

    async def _recv(self, ws, action: str):
        """Next frame whose action is `action`, or asyncio.TimeoutError."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.timeout
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise asyncio.TimeoutError
            raw = await asyncio.wait_for(ws.recv(), remaining)
            try:
                data = json.loads(raw)
            except ValueError:
                continue
            if isinstance(data, dict) and data.get("action") == action:
                return data

    async def _open(self):
        ws = await websockets.connect(f"ws://{self.host}:{self.port}/remote",
                                      open_timeout=self.open_timeout, ping_interval=None)
        try:
            await ws.send(json.dumps({"action": "authenticate", "protocol": PROTOCOL,
                                      "password": self._password}))
            reply = await self._recv(ws, "authenticate")
        except BaseException:
            await ws.close()
            raise
        if not _truthy(reply.get("authenticated")):
            await ws.close()
            err = str(reply.get("error") or "").strip()
            if "protocol" in err.lower():
                raise PP6AuthError(f"ProPresenter 6 says its remote protocol is out of date "
                                   f"({err}). Update ProPresenter 6 to its latest version.")
            raise PP6AuthError("ProPresenter 6 refused the password. Use the control password "
                               "from ProPresenter 6 > Preferences > Network."
                               + (f" (It said: {err})" if err else ""))
        if "controller" in reply and not _truthy(reply["controller"]):
            await ws.close()
            raise PP6AuthError("That password only lets Scripture look, not control. Use the "
                               "control password from ProPresenter 6 > Preferences > Network.")
        return ws

    async def _drop(self) -> None:
        ws, self._ws = self._ws, None
        if ws is not None:
            try:
                await asyncio.wait_for(ws.close(), 1.0)
            except Exception:  # noqa: BLE001 - already broken, nothing to save
                pass

    async def _run(self, op):
        """op(ws) on the one open connection, serialised; reconnects once on a transport
        failure. PP6Error (wrong password, no message) is not retried."""
        async with self._lock:
            for attempt in (0, 1):
                try:
                    if self._ws is None:
                        self._ws = await self._open()
                    return await op(self._ws)
                except PP6Error:
                    raise
                except (OSError, asyncio.TimeoutError, WebSocketException) as e:
                    await self._drop()
                    if attempt:
                        raise PP6Unreachable(
                            f"Can't reach ProPresenter 6 at {self.where}. In ProPresenter 6 open "
                            "Preferences > Network, tick Enable Network and Remote, and check "
                            "the port and that both Macs are on the same cable/network.") from e

    # ------------------------------------------------------------ messages

    async def _messages(self, ws) -> list:
        await ws.send(json.dumps({"action": "messageRequest"}))
        reply = await self._recv(ws, "messageRequest")
        return reply.get("messages") or []

    def _no_message(self) -> PP6NoMessage:
        return PP6NoMessage(f'ProPresenter 6 has no message called "{self.title}". In ProPresenter 6 '
                            f'make a Message named "{self.title}" with ${{Verse}} and ${{Reference}} in it.')

    async def find_message(self) -> dict:
        """{"index", "title", "tokens"} of the Scripture message; PP6NoMessage if missing."""
        async def op(ws):
            return pick_message(await self._messages(ws), self.title)
        m = await self._run(op)
        if m is None:
            raise self._no_message()
        return m

    # ------------------------------------------------------------ same interface as PP7

    async def status(self) -> dict:
        async def op(ws):
            return None
        try:
            await self._run(op)
            return {"connected": True, "name": "ProPresenter 6", "version": 6}
        except PP6Error as e:
            return {"connected": False, "error": str(e), "found": not isinstance(e, PP6Unreachable)}

    async def show(self, reference: str, text: str) -> None:
        async def op(ws):
            m = pick_message(await self._messages(ws), self.title)
            if m is None:
                raise self._no_message()
            keys, values = map_tokens(m["tokens"], reference, text)
            self._index = m["index"]
            await ws.send(json.dumps({"action": "messageSend", "messageIndex": m["index"],
                                      "messageKeys": keys, "messageValues": values}))
        await self._run(op)

    async def clear(self) -> None:
        async def op(ws):
            index = self._index
            if index is None:
                m = pick_message(await self._messages(ws), self.title)
                if m is None:
                    raise self._no_message()
                index = m["index"]
            await ws.send(json.dumps({"action": "messageHide", "messageIndex": index}))
        await self._run(op)

    async def themes(self) -> list[dict]:
        return []  # ProPresenter 6 has no theme picker: the look lives in the message

    async def messages_visible(self) -> bool | None:
        return None  # not something the Remote protocol can tell us

    async def aclose(self) -> None:
        async with self._lock:
            await self._drop()
