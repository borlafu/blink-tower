"""Finds people, animals and vehicles in a clip, on this machine.

Runs the YOLOX-S object detector through OpenCV on the CPU, light enough for a
Raspberry Pi. It knows common object types only: it cannot tell a courier from
any other person, or see what someone is doing. The one exception is a person lying
down, which shows in the shape of their outline.
"""

from __future__ import annotations

import threading
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Optional, Sequence

import cv2
import numpy as np

from .models import ModelError, ModelFile, fetch_model
from .scene import Confidence, Person, PersonRole, SceneReport

MODEL = ModelFile(
    "object_detection_yolox/object_detection_yolox_2022nov.onnx",
    "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063",
)
INPUT_SIZE = 640
STRIDES = (8, 16, 32)
PADDING_GREY = 114
NMS_THRESHOLD = 0.5
# Between the two a detection is only a "maybe".
POSSIBLE = 0.3
CERTAIN = 0.5
# A vehicle found in the same place in most frames is parked.
SAME_PLACE_IOU = 0.6
PARKED_SHARE = 0.5
# Someone lying down is clearly wider than tall. Only the end of the clip counts:
# who is back on their feet by then got up. Two frames rule out a single misread.
LYING_SHAPE = 1.3
LYING_FRAMES = 4
LYING_MINIMUM = 2

PERSON = "person"
# COCO class numbers. Large wild animals are usually a misread pet or fox.
ANIMALS = {14: "bird", 15: "cat", 16: "dog", 17: "horse", 18: "sheep", 19: "cow",
           20: "animal", 21: "animal", 22: "animal", 23: "animal"}
VEHICLES = {1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
LABELS = {0: PERSON, **ANIMALS, **VEHICLES}


@dataclass(frozen=True)
class Box:
    label: str
    score: float
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class Sighting:
    report: SceneReport
    lying: bool = False  # Only looked for when asked.

    def merge(self, closer: SceneReport) -> SceneReport:
        """Keep a person the detector was sure of even if the closer look missed them."""

        if closer.people or self.report.confidence is Confidence.LOW:
            return closer
        return closer.model_copy(update={"people": self.report.people})


def _iou(a: Box, b: Box) -> float:
    width = min(a.x + a.width, b.x + b.width) - max(a.x, b.x)
    height = min(a.y + a.height, b.y + b.height) - max(a.y, b.y)
    if width <= 0 or height <= 0:
        return 0.0
    shared = width * height
    return shared / (a.width * a.height + b.width * b.height - shared)


def _is_lying(box: Box) -> bool:
    return box.label == PERSON and box.width >= box.height * LYING_SHAPE


def _is_parked(box: Box, frames: Sequence[Sequence[Box]]) -> bool:
    # Any vehicle label counts: the same van can read as car, then truck.
    places = sum(
        any(
            other.label in VEHICLES.values() and _iou(box, other) >= SAME_PLACE_IOU
            for other in frame
        )
        for frame in frames
    )
    return places > len(frames) * PARKED_SHARE


def _count(number: int, noun: str, plural: Optional[str] = None) -> str:
    return f"1 {noun}" if number == 1 else f"{number} {plural or noun + 's'}"


def summarize(
    frames: Sequence[Sequence[Box]], lying_frames: Sequence[bool] = ()
) -> Sighting:
    """Combine the detections of all frames into one report.

    ``lying_frames`` says, for the last frames, whether someone is lying down.
    """

    lying = sum(lying_frames) >= LYING_MINIMUM

    def certain(label: str) -> int:
        return max(
            (sum(b.label == label and b.score >= CERTAIN for b in f) for f in frames),
            default=0,
        )

    people, confidence = certain(PERSON), Confidence.HIGH
    if not people and any(b.label == PERSON for f in frames for b in f):
        people, confidence = 1, Confidence.LOW
    if lying:  # Often missed by the normal pass, so this counts as a person.
        people, confidence = max(people, 1), Confidence.HIGH

    animals = [n for n in dict.fromkeys(ANIMALS.values()) if certain(n)]
    moving = Counter(
        b.label
        for f in frames
        for b in f
        if b.label in VEHICLES.values()
        and b.score >= CERTAIN
        and not _is_parked(b, frames)
    )
    vehicles = [label for label, _ in moving.most_common()]

    seen = []
    if people:
        seen.append(
            "possibly a person"
            if confidence is Confidence.LOW
            else _count(people, PERSON, "people")
        )
    if lying:
        seen.append("someone lying down")
    seen += [_count(certain(name), name, name if name == "sheep" else None)
             for name in animals]
    seen += [f"a moving {name}" for name in vehicles]
    text = ", ".join(seen) or "nothing recognised"
    return Sighting(
        SceneReport(
            people=[Person(role=PersonRole.UNCLEAR, evidence="")] * people,
            animals=animals,
            vehicles=vehicles,
            behaviours=[],
            confidence=confidence,
            summary=f"{text[0].upper()}{text[1:]}.",
        ),
        lying,
    )


class Detector:
    """Blocking and CPU-bound: call it from a worker thread."""

    def __init__(self, models_dir: Path) -> None:
        self._models_dir = models_dir
        self._lock = threading.Lock()  # OpenCV nets are not thread-safe.
        self._net = None
        cells, strides = [], []
        for stride in STRIDES:
            side = np.arange(INPUT_SIZE // stride)
            y, x = np.meshgrid(side, side, indexing="ij")
            cells.append(np.stack((x, y), 2).reshape(-1, 2))
            strides.append(np.full((side.size**2, 1), stride))
        self._cells = np.concatenate(cells)
        self._strides = np.concatenate(strides)

    def _detect(self, image: np.ndarray) -> list[Box]:
        height, width = image.shape[:2]
        scale = INPUT_SIZE / max(height, width)
        resized = cv2.resize(image, (round(width * scale), round(height * scale)))
        canvas = np.full((INPUT_SIZE, INPUT_SIZE, 3), PADDING_GREY, np.float32)
        canvas[: resized.shape[0], : resized.shape[1]] = resized

        if self._net is None:
            path = fetch_model(MODEL, self._models_dir)
            try:
                self._net = cv2.dnn.readNet(str(path))
            except cv2.error as exc:
                raise ModelError(f"Could not load the detector: {exc}") from exc
        self._net.setInput(np.ascontiguousarray(canvas.transpose(2, 0, 1)[None]))
        output = self._net.forward()[0]

        scores = output[:, 4:5] * output[:, 5:]
        kinds, best = scores.argmax(1), scores.max(1)
        wanted = (best >= POSSIBLE) & np.isin(kinds, list(LABELS))
        if not wanted.any():
            return []
        centres = (output[wanted, :2] + self._cells[wanted]) * self._strides[wanted]
        sizes = np.exp(output[wanted, 2:4]) * self._strides[wanted]
        boxes = np.hstack([centres - sizes / 2, sizes]) / scale
        kinds, best = kinds[wanted], best[wanted]
        keep = cv2.dnn.NMSBoxesBatched(
            boxes.tolist(), best.tolist(), kinds.tolist(), POSSIBLE, NMS_THRESHOLD
        )
        return [
            Box(LABELS[int(kinds[i])], float(best[i]), *map(float, boxes[i]))
            for i in np.asarray(keep, dtype=int).flatten()
        ]

    def _someone_lying(self, image: np.ndarray, boxes: Sequence[Box]) -> bool:
        if any(_is_lying(box) for box in boxes):
            return True
        # The model learned from people on their feet and misses many who are lying
        # down. Turning the picture puts them upright; try it both ways round.
        for turn in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE):
            for box in self._detect(cv2.rotate(image, turn)):
                unturned = replace(box, width=box.height, height=box.width)
                if box.score >= CERTAIN and _is_lying(unturned):
                    return True
        return False

    def look(self, frames: Sequence[bytes], find_lying: bool = False) -> Sighting:
        """``find_lying`` costs up to eight more passes, so only ask when needed."""

        with self._lock:
            images = [
                cv2.imdecode(np.frombuffer(frame, np.uint8), cv2.IMREAD_COLOR)
                for frame in frames
            ]
            found = [self._detect(image) for image in images]
            lying = []
            if find_lying:
                last = list(zip(images, found))[-LYING_FRAMES:]
                lying = [self._someone_lying(image, boxes) for image, boxes in last]
            return summarize(found, lying)
