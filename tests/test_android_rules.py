"""The Android app has its own copy of the risk rules. Both must give the same answers.

After changing a rule here, change ``android/core`` too, then refresh the shared cases:
``python -m tests.test_android_rules``. The Kotlin tests check them.
"""

import json
import random
from itertools import product
from pathlib import Path

from backend.intel.detector import LABELS, Box, summarize
from backend.intel.risk import Zone, assess
from backend.intel.scene import Confidence, Person, PersonRole, SceneReport

CASES = Path(__file__).parent.parent / "android/core/src/test/resources/rule_cases.json"


def _summary_cases():
    """Random but repeatable clips, with cars that stay put and things that move."""

    rng = random.Random(7)
    names = sorted(set(LABELS.values()))
    for _ in range(80):
        things = [
            (rng.choice(names), rng.choice([0, 0, 40]), rng.choice([0.35, 0.6, 0.9]), i * 300)
            for i in range(rng.randint(0, 3))
        ]
        yield [
            [
                Box(name, score, left + step * index, 0, 100, 80)
                for name, step, score, left in things
                if rng.random() < 0.7
            ]
            for index in range(6)
        ]


def build() -> dict:
    risks = []
    for people, unsure, known, animals, vehicles, zone, night in product(
        range(3), (False, True), ([], ["Ana"], ["Ana", "Leo"]), ([], ["cat", "dog"]),
        ([], ["car"]), Zone, (False, True),
    ):
        scene = SceneReport(
            people=[Person(role=PersonRole.UNCLEAR, evidence="")] * people,
            animals=animals, vehicles=vehicles, behaviours=[], summary="",
            confidence=Confidence.LOW if unsure else Confidence.HIGH,
        )
        result = assess(scene, known, zone, night)
        risks.append({
            "people": people, "unsure": unsure, "known": known, "animals": animals,
            "vehicles": vehicles, "zone": zone.name, "night": night,
            "risk": result.risk.name, "reasons": list(result.reasons),
        })
    summaries = []
    for frames in _summary_cases():
        report = summarize(frames).report
        summaries.append({
            "frames": [[[b.label, b.score, b.x, b.y, b.width, b.height] for b in f] for f in frames],
            "people": len(report.people), "unsure": report.confidence is Confidence.LOW,
            "animals": report.animals, "vehicles": report.vehicles, "summary": report.summary,
        })
    return {"risks": risks, "summaries": summaries}


def test_shared_cases_are_current():
    assert json.loads(CASES.read_text()) == build(), "run: python -m tests.test_android_rules"


if __name__ == "__main__":
    CASES.write_text(json.dumps(build(), separators=(",", ":")) + "\n")
