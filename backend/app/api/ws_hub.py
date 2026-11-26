"""WebSocket Hub managing WS /api/v1/ws connections, monotonic seq, and stream cancellations."""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
from contextlib import suppress
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.api.deps import get_ws_container
from app.core.models import WsDirection, WsEventEnvelope, WsEventType
from app.core.security import SecretRedactor

logger = logging.getLogger("omniai.api.ws")

ws_router = APIRouter()


class WsHub:
    """Broadcasts schema-compliant WebSocket events with monotonic sequence IDs."""

    def __init__(self, redactor: SecretRedactor) -> None:
        self._redactor = redactor
        self._connections: set[WebSocket] = set()
        self._seq = itertools.count(1)
        self._lock = asyncio.Lock()
        self._active_streams: dict[str, asyncio.Task[None]] = {}

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections.add(websocket)

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections.discard(websocket)

    async def broadcast(
        self,
        direction: WsDirection,
        event_type: WsEventType,
        payload: dict[str, Any],
    ) -> WsEventEnvelope:
        safe_payload = self._redactor.redact_obj(payload)
        async with self._lock:
            seq_no = next(self._seq)
            targets = list(self._connections)

        envelope = WsEventEnvelope(
            seq=seq_no,
            direction=direction,
            event_type=event_type,
            payload=safe_payload,
        )
        encoded = envelope.model_dump_json()

        dead: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_text(encoded)
            except Exception:
                dead.append(ws)

        if dead:
            async with self._lock:
                for ws in dead:
                    self._connections.discard(ws)

        return envelope

    def register_stream(self, message_id: str, task: asyncio.Task[None]) -> None:
        self._active_streams[message_id] = task

    def unregister_stream(self, message_id: str) -> None:
        self._active_streams.pop(message_id, None)

    def cancel_stream(self, message_id: str) -> bool:
        task = self._active_streams.get(message_id)
        if task is None or task.done():
            return False
        task.cancel()
        return True

    async def shutdown(self) -> None:
        for task in list(self._active_streams.values()):
            if not task.done():
                task.cancel()
        if self._active_streams:
            await asyncio.gather(*self._active_streams.values(), return_exceptions=True)
        self._active_streams.clear()

        async with self._lock:
            conns = list(self._connections)
            self._connections.clear()
        for ws in conns:
            with suppress(Exception):
                await ws.close(code=1001)


@ws_router.websocket("/api/v1/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    container = get_ws_container(websocket)
    hub = container.ws_hub
    await hub.connect(websocket)
    try:
        while True:
            raw = await websocket.receive_text()
            with suppress(Exception):
                msg = json.loads(raw)
                if not isinstance(msg, dict):
                    continue
                evt_type = msg.get("event_type")
                payload = msg.get("payload")
                if not isinstance(payload, dict):
                    continue
                if evt_type == WsEventType.PTY_INPUT.value:
                    run_id = payload.get("run_id")
                    task_id = payload.get("dag_task_id")
                    data = payload.get("data")
                    if isinstance(run_id, str) and isinstance(task_id, str) and isinstance(data, str):
                        await container.cli_runner.send_pty_input(
                            run_id=run_id,
                            dag_task_id=task_id,
                            data=data,
                        )
                elif evt_type == WsEventType.PTY_RESIZE.value:
                    run_id = payload.get("run_id")
                    task_id = payload.get("dag_task_id")
                    cols = payload.get("cols")
                    rows = payload.get("rows")
                    if (
                        isinstance(run_id, str)
                        and isinstance(task_id, str)
                        and isinstance(cols, int)
                        and isinstance(rows, int)
                    ):
                        await container.cli_runner.resize_pty(
                            run_id=run_id,
                            dag_task_id=task_id,
                            cols=cols,
                            rows=rows,
                        )
    except WebSocketDisconnect:
        await hub.disconnect(websocket)
    except Exception:
        await hub.disconnect(websocket)
