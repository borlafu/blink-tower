# Blink Tower: instructions for coding agents

Self-hosted control panel for Blink cameras: a wall of every camera, plus
optional analysis that ranks motion clips by risk. FastAPI backend, plain
JavaScript frontend with no build step. It should stay light enough for a
Raspberry Pi 4.

Read `README.md` first, `docs/intelligence.md` before touching clip analysis, and
`deploy/README.md` before touching access or deployment.

## Commands

```bash
python -m venv .venv && source .venv/bin/activate   # Python 3.11+
pip install -r requirements-dev.txt
python -m pytest                                    # all tests; needs ffmpeg
python -m pytest tests/test_risk.py                 # one file
uvicorn backend.main:app --no-proxy-headers         # http://localhost:8000
```

The Python code has no linter, type checker or CI, so run the tests before you finish.
They need no Blink account, model download or AI service. Keep it that way: use
stand-ins like those in `tests/`.

The Android app in `android/` is built and tested by
`.github/workflows/android.yml`. `cd android && ./gradlew :core:test` needs no
Android SDK. Only its emulator test downloads the models.

## Where things are

- `backend/main.py`: app startup, routes, access gate and security headers.
- `backend/blink_client.py`: everything that talks to Blink, through blinkpy.
- `backend/liveview.py`: live view, repackaged by ffmpeg.
- `backend/intel/`: clip analysis.
  - `pipeline.py`: the background worker that runs the steps below.
  - `sources.py`: clips from Blink, or from `INTEL_CLIPS_DIR`.
  - `detector.py`, `faces.py`: on-device models, downloaded by `models.py`.
  - `vision.py`: the prompt and errors shared by the optional second look.
    Backends: `claude_plan_vision.py`, `claude_vision.py`, `ollama_vision.py`.
  - `scene.py`: what a model may report. `risk.py`: how that becomes a risk level.
  - `care.py`: alerts for looking after someone. `notify.py`: sends them to a phone.
  - `store.py`: SQLite. `routes.py`: `/api/intel/*`.
- `frontend/`: `app.js` runs the camera wall, `intel.js` the events,
  `pixel-art.js` the watching cameras. It shares the landing page's look.
- `android/`: a phone app that ranks clips by itself. `core` is plain Kotlin (Blink,
  detection, risk rules), `app` is the Android part. See `android/README.md`.
- `docs/index.html`, `style.css`, `site.js`, `pixels.js`: the public landing page
  (GitHub Pages). `pixels.js` draws all its pixel art; fonts are in `docs/fonts/`.
  The app has its own copy of `pixels.js` and the fonts in `frontend/`, because
  GitHub Pages serves only `docs/`. Change both; `tests/test_frontend.py` checks.

Each clip goes through: fetch, detect on 12 frames, match faces if a person is
visible and someone is enrolled, optional second look if a person is visible,
then the risk rules.

## Rules to keep

### Privacy

- Nothing goes to an AI service by default (`INTEL_PROVIDER=detector`). Anything
  that sends frames off the machine must be opt-in and described in
  `docs/intelligence.md`.
- Phone alerts are opt-in text: a camera name and a time, never a picture or a
  person's name. The ntfy address works like a password, so keep it out of errors.
- Face matching stays local. Never ask a vision model who someone is.
- Never add a Claude sign-in, or read, store or forward Claude plan credentials.
  `claude-plan` only runs the `claude` command its owner signed in to;
  [Anthropic's terms](https://code.claude.com/docs/en/legal-and-compliance) are
  the reason.
- Never commit or print `.env`, `blink_creds.json` or `intel_data/`. They hold
  passwords, recordings and face data.

### Risk

- Only `risk.py` sets a risk level. Models report what is visible, and every
  ranking carries its reasons.
- When unsure, rank higher: a clip that could not be analysed is Medium, not Low.
- If the second look fails or hits its daily limit, still rank the clip from the
  on-device result.
- Care alerts are not an emergency alarm. Keep saying so in the app and docs, along
  with what they miss.
- When you change a rule, update `tests/test_risk.py` and the rules in
  `docs/intelligence.md`, then the Android copy in `android/core`.
  `tests/test_android_rules.py` checks that both agree.

### Security

- The app has no login and accepts only requests from its own machine. Do not
  weaken `backend/access.py`, and keep `--no-proxy-headers`.
- State-changing `/api/*` calls need the `X-Requested-With: blink-tower` header.
  `frontend/api.js` adds it.
- Render text with `textContent`, never `innerHTML`. Camera names and model
  output are untrusted. The content security policy also blocks inline scripts
  and styles.
- Pass camera names through `backend/paths.py` before using them as file paths.
- Keep model downloads pinned to a commit and a SHA-256 checksum.

### Blink

- Blink has no local API: every camera request goes through its cloud. Do not
  poll for clips more often than every 30 seconds, and remember that snapshots
  and live view drain camera batteries.
- One running copy handles one Blink account.

## Conventions

- API replies are `{"success", "data", "error"}`.
- Run slow or blocking work, such as model inference, in `asyncio.to_thread`.
- A new setting needs its loader (`backend/config.py` or
  `backend/intel/config.py`) and `.env.example`. Add it to
  `docs/intelligence.md` if it affects clip analysis, and to
  `deploy/.env.docker.example` if Docker users need to change it.
- A new second-look backend needs an async `describe(frames)` that returns a
  `SceneReport` and raises `VisionUnavailable` or `VisionFailed`, plus an entry
  in `DEFAULT_MODELS` and `build_vision`, and its own tests.
- Commit messages follow `feat:`, `fix:`, `docs:`, `chore:`.
- Say what you could not test. Real cameras, a Raspberry Pi and live AI replies
  usually cannot be tested from a development machine.
