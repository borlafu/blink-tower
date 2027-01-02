<a href="https://borlafu.github.io/blink-tower/"><img src="docs/img/banner.gif" alt="Blink Tower: every camera, one wall. Three pixel art security cameras look around on a white tiled wall." width="100%"></a>

# Blink Tower

Watch **all your Blink cameras at once** from a small app on your own machine,
and let it put the motion clips that matter at the top.

**[See the site](https://borlafu.github.io/blink-tower/)** ·
[Quick start](#setup) · [Clip analysis](docs/intelligence.md) ·
[Safe deployment](deploy/README.md)

![The Blink Tower app: motion events ranked from High to Low above the camera wall](docs/img/app.png)

_The app with made-up cameras and drawn scenes._

## What it does

| | |
| --- | --- |
| **One wall** | Every camera side by side, grouped by location. Drag to reorder, hide what you never watch. |
| **Two refresh speeds** | Plugged-in cameras every 5 seconds, battery cameras every minute. Change either in the header. |
| **Live view** | Blink's real video stream for one camera at a time, with a hard timeout to spare the battery. |
| **Camera details** | Battery, signal, temperature, motion setting, firmware and last motion clip. |
| **Ranked clips** (new, optional) | Finds people, animals and vehicles in motion clips and lists the riskiest first, with reasons. |
| **Known faces** (new, optional) | Recognises the people you enrol. Matching stays on your machine. |
| **Second look** (new, optional) | Your Claude plan, a Claude API key or a local model can recognise couriers and odd behaviour. |
| **Care alerts** (new, optional) | Possible falls, long quiet spells and doors used at night, sent to your phone. A help for family, not an emergency alarm. |

Clip analysis is new and has not yet been tested with real Blink clips or on a
Raspberry Pi.

## How it works

Blink has **no local API**. Even though your cameras are on your wifi, the camera
wall and live view go through Blink's cloud and need your Blink account. Battery
cameras are also not built for continuous streaming, so Blink Tower combines:

- **Snapshots (default).** Each camera is refreshed on a timer, a few seconds
  behind.
- **Live view (on demand).** **Go live** opens Blink's own stream, a proprietary
  protocol (Immedia) over TLS, and `ffmpeg` turns it into browser HLS. Blink caps
  sessions at about 5 minutes and streaming drains the battery, so each session
  has a hard timeout and a **Stop live** button.

  > Note: blinkpy 0.25.9's live-stream reader has a framing bug that delivers
  > zero video ([fronzbot/blinkpy#1262](https://github.com/fronzbot/blinkpy/issues/1262));
  > `backend/blinkpy_patches.py` patches it at startup.

- **Clip analysis (optional).** Motion clips are searched on your own machine, then
  fixed rules set the risk level.

Built on [`blinkpy`](https://github.com/fronzbot/blinkpy), FastAPI and plain
JavaScript with [`hls.js`](https://github.com/video-dev/hls.js). No build step.

## On an Android phone

There is a [prototype app](android/README.md) that ranks your recent clips on the
phone itself, without a Raspberry Pi or computer.

## Requirements

- Python 3.11+
- `ffmpeg` on your PATH (needed for live view and clip analysis; snapshots work without it)
  - macOS: `brew install ffmpeg`

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# edit .env: set BLINK_USERNAME and BLINK_PASSWORD
```

## Run

```bash
uvicorn backend.main:app --no-proxy-headers
# then open http://localhost:8000
```

Prefer containers? `deploy/docker-compose.yml` runs the app behind a
password-protected proxy in one command — see
[deploy/README.md](deploy/README.md).

First launch:

1. Click **Connect to Blink**.
2. Blink emails a **2FA pin** — enter it in the app.
3. The session is cached to `blink_creds.json`, so 2FA is only needed once.
4. Your cameras appear grouped by location and start refreshing.

Click **Go live** on a camera for real video; **Stop live** returns to
snapshots.

## Clip analysis

Off by default. Add `INTEL_ENABLED=1` to `.env` and restart. Events then appear
above the camera wall, riskiest first. Open **People and camera zones** to enrol
your household and mark private areas.

| Risk | For example |
| --- | --- |
| **High** | Someone unknown in a private zone, or at an entrance at night |
| **Medium** | Someone unknown at an entrance by day, or a clip too dark to judge |
| **Low** | People you enrolled, animals, vehicles |
| **Info** | Nothing of interest |

It is designed to be light enough for a Raspberry Pi 4 or 5. By default no frames
go to an AI service. They go to Anthropic only if you connect your Claude plan or a
Claude API key. It helps you sort clips and is not an alarm, so keep Blink's own
notifications on.

[docs/intelligence.md](docs/intelligence.md) covers setup, all the risk rules,
privacy, local clip access and running two Blink accounts.

## Arranging the grid

- **Reorder:** drag a tile by the **four-arrow** handle next to its name, with a
  mouse or a finger, or focus the handle and use the arrow keys. Reordering is within a location — tiles do not move between Blink
  networks.
- **Hide / show:** **Hide** removes a tile and **stops polling it**, so a camera
  you never watch costs no Blink cloud calls and no battery. Hidden cameras
  appear as **Show `<name>`** buttons under their location, next to a
  **Show all** shortcut.
- Order and hidden cameras are remembered **per browser** (`localStorage`, key
  `blink-tower.layout.v1`) — not per Blink account, so a different browser or
  device starts from the default layout. Clearing site data resets it.
- Camera info on the tiles is re-read once a minute. This costs no extra Blink
  calls: it reads the values the snapshot polling already refreshed.

## Configuration

Snapshot refresh rates, tile order and hidden cameras are all chosen in the UI
(not config). Remaining optional knobs live in `.env` (see `.env.example`): a
protective capture floor, live-view timeout, creds/HLS paths, bind host/port. By
default the server binds to `127.0.0.1` (local only).

## Security

**The app has no login of its own, and refuses to pretend otherwise:** every
request that did not come from the machine it runs on is rejected with `403`.
Authentication belongs to a reverse proxy or VPN in front of it.

See **[deploy/README.md](deploy/README.md)** for three ready-made recipes: Docker
Compose (app + authenticating proxy in one command), Caddy with a password and
HTTPS for the LAN, and Tailscale for remote access.

- **Loopback is enforced, not merely suggested.** The gate
  (`backend/access.py`) checks the peer address of every request — including
  `/hls/*`, where live video segments live — so `uvicorn --host 0.0.0.0` no
  longer quietly exposes anything. The startup warning is just an early hint;
  the enforcement does not depend on it.
- **Run uvicorn with `--no-proxy-headers`.** Uvicorn enables proxy headers by
  default and then replaces the peer address with `X-Forwarded-For`, which makes
  every proxied client look remote and get refused. `python -m backend.main`
  sets this for you. Never combine proxy headers with
  `--forwarded-allow-ips '*'` — that lets anyone spoof a loopback address.
- **CSRF.** State-changing `/api/*` calls must carry
  `X-Requested-With: blink-tower`. A custom header cannot be sent cross-origin
  without a CORS preflight, which this app never grants. This matters even behind
  a proxy password: browsers cache HTTP basic-auth credentials and will attach
  them to cross-site requests.
- **Hardening headers** on every response: a CSP (`default-src 'self'`, with
  `blob:` allowed for `media-src`/`worker-src` because hls.js needs it),
  `nosniff`, `no-referrer`, `X-Frame-Options: DENY`, and `no-store` on HLS.
- **Credentials come from the environment only** — never hardcoded. `.env` and
  the cached session file `blink_creds.json` are gitignored; do not commit
  them. The session file holds your Blink account password and refresh tokens,
  and is written with `0600` (owner-only) permissions.
- **Error messages are verbose on purpose.** Upstream Blink/blinkpy failure
  text is passed through to the client to make local debugging possible. That is
  fine for a single local user and a needless leak to anyone else.
- Camera names arriving from the Blink cloud are sanitized before being used as
  filesystem paths (`backend/paths.py`), and rendered with `textContent` in the
  frontend — no path traversal, no XSS.

What this still does **not** give you: a password owned by the app. Whoever gets
through your proxy or onto your tailnet sees the cameras. The authorization
decision in `backend/access.py` is written as a single swappable predicate so an
app-level session login can be added there without touching anything else.

## Limitations

- Snapshots are near-live (a few seconds behind), not video.
- Live view depends on Blink's undocumented liveview endpoint and may end early
  or fail if the camera is busy/offline; the app reports the error and falls
  back to snapshots.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## License

MIT — see [LICENSE](LICENSE). The vendored `frontend/vendor/hls.min.js` is
Apache-2.0; see [frontend/vendor/README.md](frontend/vendor/README.md). The fonts
in `frontend/fonts/` and `docs/fonts/` are under the SIL Open Font License.
