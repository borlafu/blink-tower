import os
import subprocess

import pytest

# backend.config refuses to load without credentials; these are never sent.
os.environ["BLINK_USERNAME"] = "test@example.com"
os.environ["BLINK_PASSWORD"] = "test"
os.environ["BLINK_CREDS_PATH"] = "/nonexistent/creds.json"


@pytest.fixture(scope="session")
def clip(tmp_path_factory):
    """A real four-second MP4."""

    path = tmp_path_factory.mktemp("clip") / "clip.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
         "testsrc=duration=4:size=1280x720:rate=10", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return path
