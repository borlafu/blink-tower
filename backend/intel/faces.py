"""Matches faces against enrolled people, entirely on this machine.

Uses OpenCV's YuNet detector and SFace recogniser on the CPU. Only the numeric
face template of an enrolled photo is stored; the photo is discarded. Faces that
match nobody are not stored at all.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import threading
import urllib.request
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

import cv2
import numpy as np

_ZOO = (
    "https://media.githubusercontent.com/media/opencv/opencv_zoo/"
    "48b10fa505aeb51fbd127fc60a5c660040e823b7/models/"
)
DOWNLOAD_TIMEOUT_SECONDS = 120
DETECTION_SCORE = 0.8
NMS_THRESHOLD = 0.3
DETECTION_TOP_K = 50
MAX_IMAGE_SIDE = 1920
MIN_FACE_PIXELS = 40  # Smaller faces carry too little detail to trust.
# One lucky frame is not enough to call a stranger family.
MIN_MATCHING_FRAMES = 2


@dataclass(frozen=True)
class _Model:
    path: str
    sha256: str


DETECTOR = _Model(
    "face_detection_yunet/face_detection_yunet_2023mar.onnx",
    "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
)
RECOGNISER = _Model(
    "face_recognition_sface/face_recognition_sface_2021dec.onnx",
    "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
)


class FaceError(RuntimeError):
    """A face could not be read, or the models are unavailable."""


def _fetch(model: _Model, directory: Path) -> Path:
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
        raise FaceError(f"Could not download the face model: {exc}") from exc
    if hashlib.sha256(data).hexdigest() != model.sha256:
        raise FaceError("The downloaded face model failed its checksum.")
    handle, tmp = tempfile.mkstemp(dir=directory)
    with os.fdopen(handle, "wb") as out:
        out.write(data)
    os.replace(tmp, target)
    return target


class FaceMatcher:
    """Blocking and CPU-bound: call it from a worker thread."""

    def __init__(self, models_dir: Path, threshold: float) -> None:
        self._models_dir = models_dir
        self._threshold = threshold
        self._lock = threading.Lock()  # OpenCV nets are not thread-safe.
        self._detector = None
        self._recogniser = None

    def _load(self) -> None:
        if self._recogniser is not None:
            return
        detector = _fetch(DETECTOR, self._models_dir)
        recogniser = _fetch(RECOGNISER, self._models_dir)
        try:
            self._detector = cv2.FaceDetectorYN.create(
                str(detector), "", (320, 320),
                DETECTION_SCORE, NMS_THRESHOLD, DETECTION_TOP_K,
            )
            self._recogniser = cv2.FaceRecognizerSF.create(str(recogniser), "")
        except cv2.error as exc:
            raise FaceError(f"Could not load the face models: {exc}") from exc

    def _templates(self, jpeg: bytes) -> list[np.ndarray]:
        """Unit-length templates for every usable face in an encoded image."""

        try:
            image = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        except cv2.error:
            image = None
        if image is None:
            raise FaceError("That file is not a readable image.")
        height, width = image.shape[:2]
        scale = MAX_IMAGE_SIDE / max(height, width)
        if scale < 1:
            image = cv2.resize(image, None, fx=scale, fy=scale)
            height, width = image.shape[:2]

        with self._lock:
            self._load()
            self._detector.setInputSize((width, height))
            _, faces = self._detector.detect(image)
            templates = []
            for face in faces if faces is not None else []:
                if min(face[2], face[3]) < MIN_FACE_PIXELS:
                    continue
                aligned = self._recogniser.alignCrop(image, face)
                feature = self._recogniser.feature(aligned).flatten()
                templates.append(feature / np.linalg.norm(feature))
        return templates

    def enrol(self, photo: bytes) -> bytes:
        """Return the face template of a photo that shows exactly one face."""

        templates = self._templates(photo)
        if not templates:
            raise FaceError("No clear face found. Use a sharper, closer photo.")
        if len(templates) > 1:
            raise FaceError("More than one face found. Use a photo of one person.")
        return templates[0].astype("<f4").tobytes()

    def match(
        self, frames: Sequence[bytes], enrolled: Mapping[int, Sequence[bytes]]
    ) -> set[int]:
        """Return the ids of enrolled people seen in enough of the frames."""

        gallery = {
            person: np.stack([np.frombuffer(t, "<f4") for t in templates])
            for person, templates in enrolled.items()
            if templates
        }
        if not gallery:
            return set()
        sightings: Counter[int] = Counter()
        for frame in frames:
            seen = set()
            for face in self._templates(frame):
                # Each face counts for its best match only, so one face can
                # never stand in for two family members.
                score, person = max(
                    (float((rows @ face).max()), person)
                    for person, rows in gallery.items()
                )
                if score >= self._threshold:
                    seen.add(person)
            sightings.update(seen)
        return {p for p, count in sightings.items() if count >= MIN_MATCHING_FRAMES}
