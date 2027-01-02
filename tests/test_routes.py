import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.blink_client import BlinkError, client as blink
from backend.intel.faces import FaceError

CSRF = {"X-Requested-With": "blink-tower"}


@pytest.fixture
def start(monkeypatch, tmp_path):
    async def no_login():
        raise BlinkError("offline")

    monkeypatch.setattr(blink, "authenticate", no_login)
    monkeypatch.setenv("INTEL_DATA_DIR", str(tmp_path / "intel"))
    monkeypatch.setenv("INTEL_CLIPS_DIR", str(tmp_path))

    def build(enabled):
        monkeypatch.setenv("INTEL_ENABLED", "1" if enabled else "")
        return TestClient(main.app, client=("127.0.0.1", 1), headers=CSRF)
    return build


def test_off_by_default(start, tmp_path):
    with start(False) as http:
        assert http.get("/api/intel/status").json()["data"] == {"enabled": False}
        assert http.get("/api/intel/events").status_code == 409
    assert not (tmp_path / "intel").exists()


def test_people_zones_and_guards(start):
    with start(True) as http:
        faces = main.app.state.intel.faces
        faces.enrol = lambda photo: photo
        added = http.post("/api/intel/people/photo", params={"name": " Ana  B "}, content=b"abcd")
        (person,) = added.json()["data"]
        assert (person["name"], person["photos"]) == ("Ana B", 1)
        assert http.post("/api/intel/people/photo", params={"name": " "}, content=b"a").status_code == 422
        big = http.post("/api/intel/people/photo", params={"name": "x"}, content=b"a" * 10_500_000)
        assert big.status_code == 413

        def no_face(_):
            raise FaceError("No clear face found.")

        faces.enrol = no_face
        refused = http.post("/api/intel/people/photo", params={"name": "x"}, content=b"a")
        assert refused.status_code == 422 and "No clear face" in refused.json()["error"]
        assert http.delete(f"/api/intel/people/{person['id']}").json()["data"] == []

        assert http.put("/api/intel/zones", json={"camera": "Hall", "zone": "private"}).is_success
        assert http.get("/api/intel/status").json()["data"]["zones"] == {"Hall": "private"}
        assert http.get("/api/intel/events/99/clip").status_code == 404
        del http.headers["X-Requested-With"]
        assert http.delete("/api/intel/people/1").status_code == 403


def test_remote_clients_are_refused(start):
    with start(True):
        remote = TestClient(main.app, client=("192.168.1.9", 1))
        assert remote.get("/api/intel/events").status_code == 403


def test_care(start):
    with start(True) as http:
        def put(watch):
            return http.put("/api/intel/care", json={"camera": "Hall", "watch": watch})

        assert put("room").json()["data"]["cameras"] == {"Hall": "room"}
        care = http.get("/api/intel/status").json()["data"]["care"]
        assert (care["phone"], care["last_seen"], care["alerts"]) == (False, None, [])
        assert put("garden").status_code == 422
        assert http.post("/api/intel/care/test").status_code == 409
        assert put(None).json()["data"]["cameras"] == {}
