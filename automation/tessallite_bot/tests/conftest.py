"""Test folders live in memory: every state database commit is flushed to disk otherwise, and
the suite spends minutes waiting for the disk.  TESSALLITE_BOT_TEST_TMP names another folder.

Child processes the tests start (``python -m tessallite_bot.launch``) import the package from
this checkout, without a PYTHONPATH set by hand."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path


_FOLDER = os.environ.get("TESSALLITE_BOT_TEST_TMP") or "/dev/shm"
if os.path.isdir(_FOLDER) and os.access(_FOLDER, os.W_OK):
    os.environ["TMPDIR"] = _FOLDER
    tempfile.tempdir = _FOLDER

_PACKAGE_ROOT = str(Path(__file__).resolve().parents[2])
os.environ["PYTHONPATH"] = os.pathsep.join(
    [_PACKAGE_ROOT] + [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p and p != _PACKAGE_ROOT])

