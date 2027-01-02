"""Downloads the small on-device models once and verifies them."""

from __future__ import annotations

import hashlib
import os
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

_ZOO = (
    "https://media.githubusercontent.com/media/opencv/opencv_zoo/"
    "48b10fa505aeb51fbd127fc60a5c660040e823b7/models/"
)
DOWNLOAD_TIMEOUT_SECONDS = 120


class ModelError(RuntimeError):
    """An on-device model could not be downloaded or loaded."""


@dataclass(frozen=True)
class ModelFile:
    path: str
    sha256: str


def fetch_model(model: ModelFile, directory: Path) -> Path:
    """Return the local model file, downloading and verifying it once."""

    target = directory / Path(model.path).name
    if target.exists():
        if hashlib.sha256(target.read_bytes()).hexdigest() == model.sha256:
            return target
        target.unlink()
    directory.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(
            _ZOO + model.path, timeout=DOWNLOAD_TIMEOUT_SECONDS
        ) as response:
            data = response.read()
    except OSError as exc:
        raise ModelError(f"Could not download a model: {exc}") from exc
    if hashlib.sha256(data).hexdigest() != model.sha256:
        raise ModelError("A downloaded model failed its checksum.")
    handle, tmp = tempfile.mkstemp(dir=directory)
    with os.fdopen(handle, "wb") as out:
        out.write(data)
    os.replace(tmp, target)
    return target
