"""Custom PNG and JPEG Bot avatar lifecycle and authentication.

No external image libraries, and no image data is exposed without a valid API token.
"""
from __future__ import annotations

import shutil
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from starlette.testclient import TestClient

from tessallite_bot.config import load_config
from tessallite_bot.coordinator import Coordinator
from tessallite_bot.tests.test_web import build_test_config
from tessallite_bot.web.app import create_app
from tessallite_bot.web.routes_bots import valid_png

TOKEN = "a-test-secret"


def png_chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xffffffff)


def valid_sample_png() -> bytes:
    header = struct.pack(">IIBBBBB", 2, 2, 8, 6, 0, 0, 0)
    row = b"\x00" + b"\x00\x88\x44\xff" * 2
    return (b"\x89PNG\r\n\x1a\n" +
            png_chunk(b"IHDR", header) +
            png_chunk(b"IDAT", zlib.compress(row + row)) +
            png_chunk(b"IEND", b""))


class TestBotAvatarEndpoints(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bot-avatar-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        cfg = build_test_config(self.tmp, token=TOKEN)
        cfg.source.write_text(cfg.source.read_text(encoding="utf-8") + """
[operators.atlas]
display_name = "Atlas"
machine = "localtest"
instructions = "Review carefully"
""", encoding="utf-8")
        self.coordinator = Coordinator(load_config(cfg.source))
        self.addCleanup(self.coordinator.close)
        self.client = TestClient(create_app(self.coordinator.config, self.coordinator))
        self.auth = {"Authorization": "Bearer " + TOKEN}

    def test_png_upload_get_remove_and_private_storage(self):
        url = "/api/bots/atlas/avatar"
        image = valid_sample_png()
        self.assertTrue(valid_png(image))
        self.assertEqual(self.client.get(url, headers=self.auth).status_code, 404)
        uploaded = self.client.put(url, headers={**self.auth, "Content-Type":"image/png"}, content=image)
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        got = self.client.get(url, headers=self.auth)
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.content, image)
        self.assertEqual(got.headers["content-type"], "image/png")
        self.assertEqual(got.headers["cache-control"], "private, no-store")
        stored = self.coordinator.config.source.parent / "bot-avatars" / "atlas.png"
        self.assertEqual(stored.read_bytes(), image)
        self.assertEqual(self.client.delete(url, headers=self.auth).status_code, 200)
        self.assertFalse(stored.exists())

    def test_jpeg_upload_replaces_png_and_is_served_as_jpeg(self):
        url = "/api/bots/atlas/avatar"
        folder = self.coordinator.config.source.parent / "bot-avatars"
        jpeg = (b"\xff\xd8" + b"\xff\xc0\x00\x11\x08\x00\x20\x00\x30\x03"
                + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01" + b"\xff\xd9")
        self.assertEqual(self.client.put(url, content=valid_sample_png(),
                                         headers={**self.auth, "Content-Type": "image/png"}).status_code, 200)
        put = self.client.put(url, content=jpeg, headers={**self.auth, "Content-Type": "image/jpeg"})
        self.assertEqual(put.status_code, 200)
        self.assertTrue((folder / "atlas.jpg").is_file())
        self.assertFalse((folder / "atlas.png").exists())   # one picture per member
        got = self.client.get(url, headers=self.auth)
        self.assertEqual(got.headers["content-type"], "image/jpeg")
        self.assertEqual(got.content, jpeg)
        fake = self.client.put(url, content=b"\xff\xd8not a jpeg", headers={**self.auth, "Content-Type": "image/jpeg"})
        self.assertEqual(fake.status_code, 400)
        self.assertEqual(self.client.delete(url, headers=self.auth).status_code, 200)
        self.assertFalse((folder / "atlas.jpg").exists())

    def test_deleting_bot_removes_its_uploaded_png(self):
        url = "/api/bots/atlas/avatar"
        uploaded = self.client.put(url, headers={**self.auth, "Content-Type":"image/png"}, content=valid_sample_png())
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        file = self.coordinator.config.source.parent / "bot-avatars" / "atlas.png"
        self.assertTrue(file.exists())
        deletion = self.client.delete("/api/settings/operators/atlas", headers=self.auth)
        self.assertEqual(deletion.status_code, 200, deletion.text)
        self.assertFalse(file.exists())

    def test_rejects_invalid_png_types_crc_and_dimensions(self):
        url = "/api/bots/atlas/avatar"
        good = valid_sample_png()
        for content, content_type, expected in [
            (b"<svg/>", "image/png", 400),
            (good, "image/gif", 415),     # an unsupported picture type
            (good, "image/jpeg", 400),    # a PNG labelled as JPEG is not a valid JPEG
            (good[:-5], "image/png", 400),
            (b"\x00" * (2 * 1024 * 1024 + 1), "image/png", 413),
        ]:
            r = self.client.put(url, headers={**self.auth, "Content-Type":content_type}, content=content)
            self.assertEqual(r.status_code, expected, (content_type, len(content),r.text))
        broken = bytearray(good)
        broken[36] ^= 1
        self.assertFalse(valid_png(bytes(broken)))

    def test_authentication_unknown_bot_and_no_path_traversal(self):
        self.assertEqual(self.client.get("/api/bots/atlas/avatar").status_code, 401)
        self.assertEqual(self.client.put("/api/bots/atlas/avatar",
            headers={"Content-Type":"image/png"}, content=valid_sample_png()).status_code, 401)
        self.assertEqual(self.client.put("/api/bots/nonexistent/avatar",
            headers={**self.auth,"Content-Type":"image/png"}, content=valid_sample_png()).status_code, 404)
        self.assertEqual(self.client.get("/api/bots/..%2F..%2Fsecret/avatar", headers=self.auth).status_code, 404)

    def test_machine_and_tool_with_same_name_have_independent_pictures(self):
        source = self.coordinator.config.source
        with source.open("a", encoding="utf-8") as config:
            config.write("""
[tools.localtest]
label = "Chief"
description = "Decide"
adapter = "chief_of_staff"
enabled = true
""")
        self.coordinator.config = load_config(source)
        machine = "/api/machines/localtest/avatar"
        tool = "/api/tools/localtest/avatar"
        headers = {**self.auth, "Content-Type": "image/png"}
        image = valid_sample_png()
        for url in (machine, tool):
            self.assertEqual(self.client.get(url).status_code, 401)
            self.assertEqual(self.client.get(url, headers=self.auth).status_code, 404)
            self.assertEqual(self.client.put(url, content=image, headers=headers).status_code, 200)
            self.assertEqual(self.client.get(url, headers=self.auth).content, image)
        self.assertEqual(self.client.delete(tool, headers=self.auth).status_code, 200)
        self.assertEqual(self.client.get(tool, headers=self.auth).status_code, 404)
        self.assertEqual(self.client.get(machine, headers=self.auth).content, image)

    def test_harness_picture_has_its_own_store_and_goes_with_the_harness(self):
        # the GPT reviewer has no Bot: the fleet board shows its harness's picture
        source = self.coordinator.config.source
        source.write_text(source.read_text(encoding="utf-8") + """
[agents.gpt]
command = "true"
args = []
prompt_via = "stdin"
message_file = false
""", encoding="utf-8")
        self.coordinator.config = load_config(source)
        url = "/api/harnesses/gpt/avatar"
        image = valid_sample_png()
        self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(self.client.put("/api/harnesses/nonexistent/avatar", content=image,
                                         headers={**self.auth, "Content-Type": "image/png"}).status_code, 404)
        self.assertEqual(self.client.put(url, content=image, headers={**self.auth, "Content-Type": "image/png"}).status_code, 200)
        self.assertEqual(self.client.get(url, headers=self.auth).content, image)
        stored = source.parent / "bot-avatars" / "harnesses" / "gpt.png"
        self.assertEqual(stored.read_bytes(), image)
        self.assertEqual(self.client.get("/api/bots/gpt/avatar", headers=self.auth).status_code, 404)  # not a Bot's picture
        deletion = self.client.delete("/api/settings/agents/gpt", headers=self.auth)
        self.assertEqual(deletion.status_code, 200, deletion.text)
        self.assertFalse(stored.exists())


if __name__ == "__main__":
    unittest.main()
