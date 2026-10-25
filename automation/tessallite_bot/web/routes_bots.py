"""Private PNG identity images for configured Bots; no image data in TOML."""
from __future__ import annotations

import os
import re
import struct
import tempfile
import zlib
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from ..config_sections import CHIEF_ID

router = APIRouter(prefix="/api/bots", tags=["bots"])
MAX_AVATAR_BYTES = 2 * 1024 * 1024
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
BOT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def _avatar_file(request: Request, bot_id: str) -> Path:
    known = bot_id == CHIEF_ID or bot_id in request.app.state.coordinator.config.operators
    if not BOT_ID.fullmatch(bot_id) or not known:
        raise HTTPException(status_code=404, detail="Bot not found")
    return request.app.state.coordinator.config.source.parent / "bot-avatars" / f"{bot_id}.png"


def valid_png(blob: bytes) -> bool:
    """Validate PNG framing, dimensions and CRC without trusting file extensions."""
    if not blob.startswith(PNG_MAGIC):
        return False
    pos = len(PNG_MAGIC)
    ihdr = idat = iend = False
    for _ in range(256):
        if pos + 12 > len(blob):
            return False
        length = struct.unpack_from(">I", blob, pos)[0]
        kind = blob[pos + 4:pos + 8]
        end = pos + 12 + length
        if end > len(blob):
            return False
        chunk = blob[pos + 8:end - 4]
        crc = struct.unpack_from(">I", blob, end - 4)[0]
        if zlib.crc32(kind + chunk) & 0xffffffff != crc:
            return False
        if not ihdr:
            if kind != b"IHDR" or length != 13:
                return False
            width, height = struct.unpack_from(">II", chunk)
            if not (1 <= width <= 2048 and 1 <= height <= 2048):
                return False
            if chunk[9] not in (0, 2, 3, 4, 6) or chunk[10:12] != b"\x00\x00" or chunk[12] not in (0, 1):
                return False
            ihdr = True
        elif kind == b"IHDR":
            return False
        if kind == b"IDAT":
            idat = True
        if kind == b"IEND":
            if length:
                return False
            iend = True
            pos = end
            break
        pos = end
    return ihdr and idat and iend and pos == len(blob)


@router.get("/{bot_id}/avatar")
async def get_avatar(bot_id: str, request: Request) -> FileResponse:
    file = _avatar_file(request, bot_id)
    if not file.is_file():
        raise HTTPException(status_code=404, detail="Bot has no PNG avatar")
    return FileResponse(file, media_type="image/png",
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.put("/{bot_id}/avatar")
async def put_avatar(bot_id: str, request: Request) -> dict:
    file = _avatar_file(request, bot_id)
    if request.headers.get("content-type", "").split(";")[0].lower().strip() != "image/png":
        raise HTTPException(status_code=415, detail="Upload a PNG file")
    try:
        length = int(request.headers.get("content-length") or 0)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid content length") from None
    if length > MAX_AVATAR_BYTES:
        raise HTTPException(status_code=413, detail="PNG must be 2 MB or smaller")
    chunks = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_AVATAR_BYTES:
            raise HTTPException(status_code=413, detail="PNG must be 2 MB or smaller")
        chunks.append(chunk)
    blob = b"".join(chunks)
    if not valid_png(blob):
        raise HTTPException(status_code=400, detail="Invalid PNG (maximum 2048 px per dimension)")
    folder = file.parent
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".avatar-", suffix=".tmp", delete=False) as temp:
            temp_path = temp.name
            temp.write(blob)
        os.chmod(temp_path, 0o600)
        os.replace(temp_path, file)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)
    return {"ok": True, "bot_id": bot_id}


@router.delete("/{bot_id}/avatar")
async def delete_avatar(bot_id: str, request: Request) -> dict:
    file = _avatar_file(request, bot_id)
    if file.exists():
        file.unlink()
    return {"ok": True, "bot_id": bot_id}
