"""Seguimiento en tiempo real del progreso de subida de G-code / 3MF a impresoras."""

from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any, AsyncIterator

_UPLOAD_PROGRESS: dict[str, dict[str, Any]] = {}


def _prune_old_entries(max_age_sec: float = 900.0) -> None:
    now = time.monotonic()
    stale = [
        uid
        for uid, entry in _UPLOAD_PROGRESS.items()
        if (now - float(entry.get("updated_mono", now))) > max_age_sec
    ]
    for uid in stale:
        _UPLOAD_PROGRESS.pop(uid, None)


def init_upload_progress(
    upload_id: str | None,
    printer_id: str,
    protocol: str,
    total_bytes: int,
    message: str = "Preparando paquete para envío...",
) -> None:
    if not upload_id:
        return
    _prune_old_entries()
    now = time.monotonic()
    _UPLOAD_PROGRESS[upload_id] = {
        "upload_id": upload_id,
        "printer_id": printer_id,
        "protocol": protocol,
        "stage": "preparing",
        "stage_index": 1,
        "message": message,
        "bytes_sent": 0,
        "total_bytes": max(0, int(total_bytes)),
        "percent": 5.0,
        "speed_kbps": 0.0,
        "started_mono": now,
        "upload_started_mono": None,
        "updated_mono": now,
        "error": None,
    }


def update_upload_progress(
    upload_id: str | None,
    *,
    stage: str,
    stage_index: int,
    message: str,
    bytes_sent: int | None = None,
    total_bytes: int | None = None,
    percent: float | None = None,
    error: str | None = None,
) -> None:
    if not upload_id:
        return
    entry = _UPLOAD_PROGRESS.get(upload_id)
    if entry is None:
        return
    now = time.monotonic()
    entry["stage"] = stage
    entry["stage_index"] = stage_index
    entry["message"] = message
    entry["updated_mono"] = now
    if error is not None:
        entry["error"] = error
    if total_bytes is not None:
        entry["total_bytes"] = max(0, int(total_bytes))
    if bytes_sent is not None:
        entry["bytes_sent"] = max(0, int(bytes_sent))
        if entry["upload_started_mono"] is None and bytes_sent > 0:
            entry["upload_started_mono"] = now
        u_start = entry["upload_started_mono"]
        if u_start is not None and now > u_start:
            entry["speed_kbps"] = round((entry["bytes_sent"] / 1024.0) / (now - u_start), 1)
    if percent is not None:
        entry["percent"] = round(max(0.0, min(100.0, float(percent))), 1)
    elif entry["total_bytes"] > 0 and stage == "uploading":
        ratio = min(1.0, entry["bytes_sent"] / entry["total_bytes"])
        entry["percent"] = round(20.0 + ratio * 68.0, 1)


def get_upload_progress(upload_id: str) -> dict[str, Any] | None:
    entry = _UPLOAD_PROGRESS.get(upload_id)
    if entry is None:
        return None
    now = time.monotonic()
    return {
        "upload_id": entry["upload_id"],
        "printer_id": entry["printer_id"],
        "protocol": entry["protocol"],
        "stage": entry["stage"],
        "stage_index": entry["stage_index"],
        "message": entry["message"],
        "bytes_sent": entry["bytes_sent"],
        "total_bytes": entry["total_bytes"],
        "percent": entry["percent"],
        "speed_kbps": entry["speed_kbps"],
        "elapsed_sec": round(max(0.0, now - float(entry["started_mono"])), 1),
        "last_update_age_sec": round(max(0.0, now - float(entry["updated_mono"])), 1),
        "error": entry["error"],
    }


def build_multipart_upload_stream(
    *,
    field_name: str,
    filename: str,
    file_path: Path,
    upload_id: str | None,
    extra_fields: dict[str, str] | None = None,
    uploading_message: str = "Transfiriendo archivo por red...",
    after_upload_message: str = "Archivo enviado; esperando respuesta de la impresora...",
) -> tuple[AsyncIterator[bytes], str, int]:
    """Construye un stream `multipart/form-data` con tamaño exacto y reporte real de bytes."""
    boundary = f"----NikkSlicerBoundary{uuid.uuid4().hex}"
    preamble_parts: list[bytes] = []
    for k, v in (extra_fields or {}).items():
        preamble_parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{k}"\r\n\r\n'
                f"{v}\r\n"
            ).encode("utf-8")
        )
    safe_name = filename.replace('"', "_")
    file_header = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{field_name}"; filename="{safe_name}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf-8")
    epilogue = f"\r\n--{boundary}--\r\n".encode("utf-8")
    file_size = file_path.stat().st_size
    preamble = b"".join(preamble_parts) + file_header
    content_length = len(preamble) + file_size + len(epilogue)

    async def _gen() -> AsyncIterator[bytes]:
        sent = 0
        last_report = 0.0
        update_upload_progress(
            upload_id,
            stage="uploading",
            stage_index=2,
            message=uploading_message,
            bytes_sent=0,
            total_bytes=file_size,
        )
        yield preamble
        with file_path.open("rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                yield chunk
                sent += len(chunk)
                now = time.monotonic()
                if now - last_report >= 0.15 or sent >= file_size:
                    last_report = now
                    update_upload_progress(
                        upload_id,
                        stage="uploading",
                        stage_index=2,
                        message=uploading_message,
                        bytes_sent=sent,
                        total_bytes=file_size,
                    )
        yield epilogue
        update_upload_progress(
            upload_id,
            stage="verifying",
            stage_index=3,
            message=after_upload_message,
            bytes_sent=file_size,
            total_bytes=file_size,
            percent=90.0,
        )

    content_type = f"multipart/form-data; boundary={boundary}"
    return _gen(), content_type, content_length
