import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from aiohttp import web

from backend.config import ConfigError
from backend.intel.care import Care
from backend.intel.config import load_intel_settings
from backend.intel.notify import Notifier, NotifyError
from backend.intel.store import Store


def at(hour, day=2):
    return datetime(2027, 1, day, hour, tzinfo=timezone.utc)


class Phone:
    def __init__(self):
        self.titles, self.down = [], False

    async def send(self, title, message, priority):
        if self.down:
            raise NotifyError("down")
        self.titles.append(title)


@pytest.fixture
def care(tmp_path):
    settings = load_intel_settings({"INTEL_TIMEZONE": "UTC"})  # Night is 22 to 7.
    return Care(settings, Store(tmp_path / "t.db"), Phone())


def check(care, now, healthy=True):
    if healthy:
        care.all_checked(now)
    asyncio.run(care.check(now, now))


def test_quiet_spell_alerts_once_until_someone_is_seen(care):
    check(care, at(12))
    assert not care.notifier.titles  # No care cameras.
    care._store.set_care("Hall", "room", at(8))
    check(care, at(11))
    assert not care.notifier.titles
    check(care, at(12))
    check(care, at(13))
    assert care.notifier.titles == ["Nobody seen for a while"]
    care._store.saw_person("Hall", at(14))
    check(care, at(17))
    assert len(care.notifier.titles) == 1
    check(care, at(18))
    assert len(care.notifier.titles) == 2


def test_sleeping_hours_do_not_count(care):
    care._store.set_care("Hall", "room", at(20))
    check(care, at(3, day=3))
    check(care, at(8, day=3))
    assert not care.notifier.titles  # Two hours last night, one this morning.
    check(care, at(9, day=3))
    assert len(care.notifier.titles) == 1


def test_family_hears_when_clips_go_unchecked(care):
    care._store.set_care("Hall", "room", at(9))
    check(care, at(9))
    check(care, at(9) + timedelta(minutes=59), healthy=False)
    assert not care.notifier.titles
    check(care, at(10), healthy=False)
    check(care, at(11), healthy=False)
    assert care.notifier.titles == ["Care alerts are not working"]
    check(care, at(11) + timedelta(minutes=1))
    check(care, at(12) + timedelta(minutes=1), healthy=False)
    assert len(care.notifier.titles) == 2


def test_failed_alert_is_sent_later(care):
    care._store.set_care("Hall", "room", at(8))
    care.notifier.down = True
    check(care, at(12))
    assert care.problem == "down" and care._store.recent_alerts(5)[0]["waiting"]
    care.notifier.down = False
    check(care, at(12))
    assert care.problem is None and len(care.notifier.titles) == 1


def test_ntfy_request_and_errors_that_keep_the_address_secret():
    seen = []

    async def topic(request):
        seen.append((request.headers["Title"], request.headers["Priority"],
                     request.headers["Authorization"], await request.text()))
        return web.Response(status=200 if len(seen) == 1 else 403)

    async def run():
        app = web.Application()
        app.router.add_post("/secret-topic", topic)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        phone = Notifier(f"http://127.0.0.1:{port}/secret-topic", "tk_1")
        await phone.send("Possible fall", "Sal\u00f3n", 5)
        with pytest.raises(NotifyError, match="status 403"):
            await phone.send("Possible fall", "x", 5)
        await runner.cleanup()
        with pytest.raises(NotifyError) as error:
            await phone.send("Possible fall", "x", 5)
        assert "secret-topic" not in str(error.value)

    asyncio.run(run())
    assert seen[0] == ("Possible fall", "5", "Bearer tk_1", "Sal\u00f3n")


@pytest.mark.parametrize("url", ["ntfy.sh/topic", "https://ntfy.sh", "https://ntfy.sh/"])
def test_bad_address_is_refused_without_repeating_it(url):
    with pytest.raises(ConfigError) as error:
        load_intel_settings({"INTEL_NOTIFY_URL": url})
    assert url not in str(error.value).replace("https://ntfy.sh/your-topic", "")
