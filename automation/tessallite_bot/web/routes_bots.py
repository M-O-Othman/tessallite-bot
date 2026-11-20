"""Private PNG or JPEG identity pictures for Bots, the Chief of Staff and harnesses (for example the
GPT review harness on the fleet board); no image data in TOML."""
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
harness_router = APIRouter(prefix="/api/harnesses", tags=["bots"])
MAX_AVATAR_BYTES = 2 * 1024 * 1024
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
BOT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


# one picture per team member, stored as <id>.png or <id>.jpg
FORMATS = {"image/png": ".png", "image/jpeg": ".jpg"}


def avatar_files(config_source: Path, bot_id: str, kind: str = "bot") -> dict[str, Path]:
    """Every possible picture file of a member (kind "bot") or a harness (kind "harness"), by media
    type.  Harness pictures have a folder of their own, so a Bot and a harness may share a name."""
    folder = config_source.parent / "bot-avatars"
    if kind == "harness":
        folder = folder / "harnesses"
    return {media: folder / f"{bot_id}{suffix}" for media, suffix in FORMATS.items()}


def _avatar_files(request: Request, bot_id: str, kind: str = "bot") -> dict[str, Path]:
    config = request.app.state.coordinator.config
    known = bot_id in config.agents if kind == "harness" else (bot_id == CHIEF_ID or bot_id in config.operators)
    if not BOT_ID.fullmatch(bot_id) or not known:
        raise HTTPException(status_code=404, detail="Harness not found" if kind == "harness" else "Bot not found")
    return avatar_files(config.source, bot_id, kind)


def valid_jpeg(blob: bytes) -> bool:
    """Validate JPEG framing and the frame size (1 to 2048 px) without trusting extensions."""
    if not (blob.startswith(b"\xff\xd8") and blob.rstrip(b"\x00").endswith(b"\xff\xd9")):
        return False
    pos = 2
    while pos + 4 <= len(blob):
        if blob[pos] != 0xFF:
            return False
        marker = blob[pos + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        length = struct.unpack_from(">H", blob, pos + 2)[0]
        if length < 2 or pos + 2 + length > len(blob):
            return False
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if length < 7:
                return False
            height, width = struct.unpack_from(">HH", blob, pos + 5)
            return 1 <= width <= 2048 and 1 <= height <= 2048
        if marker == 0xDA:   # scan data before any frame header
            return False
        pos += 2 + length
    return False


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


def _get(files: dict[str, Path]) -> FileResponse:
    for media, file in files.items():
        if file.is_file():
            return FileResponse(file, media_type=media,
                                headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
    raise HTTPException(status_code=404, detail="No picture uploaded")


async def _put(files: dict[str, Path], request: Request) -> None:
    media = request.headers.get("content-type", "").split(";")[0].lower().strip()
    if media not in FORMATS:
        raise HTTPException(status_code=415, detail="Upload a PNG or JPG file")
    try:
        length = int(request.headers.get("content-length") or 0)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid content length") from None
    if length > MAX_AVATAR_BYTES:
        raise HTTPException(status_code=413, detail="The picture must be 2 MB or smaller")
    chunks = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_AVATAR_BYTES:
            raise HTTPException(status_code=413, detail="The picture must be 2 MB or smaller")
        chunks.append(chunk)
    blob = b"".join(chunks)
    if not (valid_png(blob) if media == "image/png" else valid_jpeg(blob)):
        raise HTTPException(status_code=400, detail="Invalid picture (PNG or JPG, at most 2048 px per side)")
    file = files[media]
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
    for other, path in files.items():   # one picture per member: drop the other format
        if other != media:
            path.unlink(missing_ok=True)


@router.get("/{bot_id}/avatar")
async def get_avatar(bot_id: str, request: Request) -> FileResponse:
    return _get(_avatar_files(request, bot_id))


@router.put("/{bot_id}/avatar")
async def put_avatar(bot_id: str, request: Request) -> dict:
    await _put(_avatar_files(request, bot_id), request)
    return {"ok": True, "bot_id": bot_id}


@router.delete("/{bot_id}/avatar")
async def delete_avatar(bot_id: str, request: Request) -> dict:
    for file in _avatar_files(request, bot_id).values():
        file.unlink(missing_ok=True)
    return {"ok": True, "bot_id": bot_id}


@harness_router.get("/{name}/avatar")
async def get_harness_avatar(name: str, request: Request) -> FileResponse:
    return _get(_avatar_files(request, name, "harness"))


@harness_router.put("/{name}/avatar")
async def put_harness_avatar(name: str, request: Request) -> dict:
    await _put(_avatar_files(request, name, "harness"), request)
    return {"ok": True, "harness": name}


@harness_router.delete("/{name}/avatar")
async def delete_harness_avatar(name: str, request: Request) -> dict:
    for file in _avatar_files(request, name, "harness").values():
        file.unlink(missing_ok=True)
    return {"ok": True, "harness": name}
