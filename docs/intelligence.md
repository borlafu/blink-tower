# Clip analysis

Blink Tower can look at every motion clip, work out what it shows, and put the
ones that matter at the top of the page. It is off until you set
`INTEL_ENABLED=1`.

## What happens to a clip

1. **Fetch.** New clips are picked up from Blink or from a local folder.
2. **Detect.** A small built-in model finds people, animals and moving vehicles in
   twelve frames, on your own machine.
3. **Match faces.** If there is a person and you have enrolled anyone, their face
   is checked, also on your own machine.
4. **Look closer (optional).** If there is a person and you set up a second model,
   it gets six frames and reports uniforms and behaviour.
5. **Rank.** Fixed rules in `backend/intel/risk.py` turn all that into a risk
   level. No model ever picks the level.

| What the clip shows | Risk |
| --- | --- |
| Nothing of interest | Info |
| Only animals, or only vehicles | Low |
| Only people you enrolled | Low |
| Mail carrier, courier or service worker * | Low by day, medium at night, high in a private zone |
| Someone unknown at an entrance | Medium by day, high at night |
| Someone unknown in a private zone | High |
| Someone unknown on a street camera | Low by day, medium at night |
| Forcing entry, climbing, a weapon, tampering with the camera * | Always high |
| Lingering, trying a handle, peering in, taking a parcel, hiding their face * | One level higher (not applied when everyone is enrolled) |
| Someone lying down on a care camera, or a fall seen by the second model * | Always high |
| Someone you enrolled at a "way out" care camera at night | Medium |
| Too dark or blurred to be sure, or analysis failed | At least medium |

\* Needs the optional second model (the lying-down check does not). Without it, a courier is an unknown person.

Each event lists the reasons for its level. You can correct the category, which
changes that event only.

## Is local access to the cameras possible?

Partly. Blink publishes no local API or RTSP stream, for cameras or for the sync
module.

| Route | Needs | Goes through Blink's cloud? |
| --- | --- | --- |
| Cloud clips | Blink subscription | Yes |
| Sync module USB clips, through blinkpy | Sync module with a USB drive, no subscription | Yes, the sync module uploads each clip on request |
| Local folder (`INTEL_CLIPS_DIR`) | A Raspberry Pi acting as the USB drive | Blink Tower does not fetch clips from Blink on this route |

The first two work with no extra setup. For the third,
[BlinkPi](https://github.com/OVR92/BlinkPi/wiki) makes a Raspberry Pi Zero 2 W
pose as the sync module's USB drive and copies clips to a network share; point
`INTEL_CLIPS_DIR` at that share. Its author says it only suits accounts without a
subscription, because with one the sync module writes to USB once a day. We have
not tested it with real hardware.

The camera wall and live view always use Blink's cloud.

## Which Raspberry Pi

Use a 64-bit Raspberry Pi OS with Python 3.11 or later.

| Hardware | What it can do |
| --- | --- |
| Pi Zero 2 W | Not enough memory for analysis. Fine as the USB drive described above |
| Pi 4 or 5 with 2 GB or more | Detection and face matching |
| Pi 5 with 4 GB or more | The same, plus Claude through your own plan |
| Pi 5 with 8 GB and a fan | Small local second models will load but are too slow for most homes |

Detection takes about 1.6 seconds a frame on a Pi 4 in
[OpenCV's benchmark](https://github.com/opencv/opencv_zoo/tree/main/benchmark), so
about 20 seconds a clip before face matching. In our test on a PC the detector used
under 200 MB of memory. We have not run Blink Tower on a Pi.

What detection alone cannot do:

- Tell a mail carrier, courier or service worker from any other person.
- See behaviour, such as trying a handle or taking a parcel.
- Name unusual wildlife: a fox may read as a dog.
- Spot people reliably when they are far away, mostly hidden or in deep shadow.

## Adding a second model

The second model only sees clips with a person in them. If it fails or is
unavailable, the clip is ranked without it and the event says so; choose
**Analyse again** later.

### Your own Claude plan

For people with Claude Pro or Max. **Six frames of each clip with a person go to
Anthropic.**

1. Install [Claude Code](https://code.claude.com/docs/en/setup) on the machine
   that runs Blink Tower. It needs 4 GB of memory.
2. As the same user that runs Blink Tower, run `claude` and sign in.
3. Set `INTEL_PROVIDER=claude-plan` in `.env` and restart.

Blink Tower runs the `claude` command and never sees your sign-in. This uses your
plan's normal limits, shared with your other Claude use. `INTEL_MODEL` is `sonnet`
by default; `haiku` is lighter.

Only use your own plan for your own cameras. Anthropic does
[not allow](https://code.claude.com/docs/en/legal-and-compliance) apps to offer
Claude sign-in or to send other people's requests through a plan, and says plan
limits assume ordinary individual use. For anything beyond that, use an API key.
This option does not work in the Docker image, which does not include Claude Code.

### A Claude API key

Set `INTEL_PROVIDER=claude` and `ANTHROPIC_API_KEY`. The same frames go to
Anthropic, and each clip with a person is billed: about 3 US cents with the
default Claude Opus 5.6, or under a tenth of a cent with
`INTEL_MODEL=claude-haiku-5-5`. Both are estimates, not measurements. Opus 5.6
requires Anthropic to retain requests for 30 days.

Both Claude options stop at 100 clips a day unless you change
`INTEL_DAILY_CLIP_LIMIT`. Failed attempts count too.

### A local model on a stronger computer

If a recent Mac or a PC with a graphics card is usually on, it can run the second
model with [Ollama](https://ollama.com) 0.12.7 or later, and nothing leaves your
network:

1. On that computer, run `ollama pull qwen3-vl:4b-instruct` (about 3.3 GB).
2. Let Ollama accept connections from the Pi (`OLLAMA_HOST`). It has no login, so
   limit that port to the Pi.
3. Set `INTEL_PROVIDER=ollama` and `INTEL_OLLAMA_URL=http://<computer>:11434`.

Keep the `-instruct` ending if you pick another size: some Ollama versions ignore
the required answer format on models that think first. Model names ending in
`cloud` are refused, because Ollama runs those on its own servers.

A Pi is a poor fit for this step. In one
[published test](https://learnopencv.com/vlm-on-edge-devices/) a 3-billion-parameter
model took 145 seconds to read one image on a Pi 5, and overheated on another task.

## Looking after someone

Care alerts help a family keep an eye on an older relative. They are off until you
choose cameras under **People, camera zones and care**. Only use them with the
person's agreement, and tell carers and visitors about the cameras.

**This is not an emergency alarm.** It can miss a fall, and a warning comes minutes
late. Keep a pendant, watch or phone that can call for help within the person's
reach.

| Alert | When | Camera setting |
| --- | --- | --- |
| Possible fall | Someone is lying down at the end of a clip | Room or way out |
| Nobody seen for a while | No care camera has seen a person for 4 daytime hours | Room or way out |
| Someone at the way out at night | Anyone is seen there during night hours | Way out |
| Care alerts are not working | Some clips could not be checked for an hour | Any |

Change the 4 hours with `INTEL_CARE_QUIET_HOURS`, and the night with
`INTEL_NIGHT_HOURS`. Enrol the person, or an indoor camera marked as a private zone
will rank them as a stranger.

### What it can miss

- **Falls Blink does not record.** Blink records when something moves. Nothing is
  recorded out of view, while a camera is disarmed or offline, or during the 10 to
  60 seconds it
  [waits between clips](https://support.blinkforhome.com/en_US/camera-settings/new-device-layout-settings).
  Someone lying still may not start a new clip, so the quiet alert is the only
  backstop, hours later.
- **Falls the model does not recognise.** Someone lying towards or away from the
  camera, partly hidden, far away or in the dark, or who ends up sitting. Someone who
  gets up before the clip ends is left out on purpose.
- **Anything while Blink Tower is off.** If its machine, internet or power fails, no
  alert can be sent. Nothing tells you that either.

It also raises false alarms: lying on a bed or sofa, exercise, or a child playing on
the floor look the same. Point care cameras at hallways, kitchens and bathroom doors
instead of beds and sofas.

**How late?** The clip has to end (up to 60 seconds), then Blink Tower polls every
minute by default and analyses the clip. Checking for someone lying down adds up to
eight detector passes, so allow about 35 seconds a clip on a Pi 4. That makes roughly
two to three minutes, longer if clips are queuing. For the shortest wait set
`INTEL_POLL_SECONDS=30` and a short clip length in the Blink app.

This has not been tested on real falls. Try it: lie down in view of each care camera
and see whether the alert arrives.

### Alerts on your phone

1. Install [ntfy](https://ntfy.sh) on your phone and subscribe to a topic with a long
   random name.
2. Set `INTEL_NOTIFY_URL=https://ntfy.sh/<that name>` in `.env` and restart.
3. Press **Send a test alert**.

Each alert holds its type, the camera name and the time. It never holds a picture or
anyone's name. It passes through ntfy's server, and anyone who knows the topic name can
read it, so keep that name secret or run your own ntfy server (`INTEL_NOTIFY_TOKEN`
sets an access token). An alert that fails to send is tried again at every check.

## Two Blink accounts

Cameras on one Blink account appear together, whichever way each location stores
its clips. Blink Tower signs in to one account at a time, so for a second account
run a second copy in its own folder, with its own `.env` and a different `PORT`,
started with `python -m backend.main`. The copies do not share events or enrolled
people.

## What leaves your machine

Care alerts leave it as short texts, only if you set `INTEL_NOTIFY_URL`.

By default, nothing is sent to an AI service. Blink's cloud still handles clips as
described above, and the detection and face models (about 75 MB) are downloaded
once and checked against fixed checksums.

Frames go to Anthropic only if you set `INTEL_PROVIDER` to `claude-plan` or
`claude`. Names and face data never do.

Enrolment photos are discarded; only a numeric template is stored, in
`intel_data/intel.db`. Removing a person deletes it. Faces that match nobody are
never stored as templates, though they remain visible in the clips until those
expire after `INTEL_RETENTION_DAYS`.

Face templates are biometric data. Enrol people only with their consent, and
check your local rules on cameras that see the street.

## Limits to know about

- **This is triage, not an alarm.** It can miss things. Keep Blink's own
  notifications on.
- A printed photo of a family member could fool the face match, and a fake
  uniform could pass by day.
- Small, dark or side-on faces will not match, so family members will sometimes
  show as unknown. A match needs two frames.
- People are counted by how many appear at once, so a stranger who walks past
  just after a family member may be missed.
- Clips appear after Blink finishes recording plus up to a minute of polling.

## Next steps

1. Phone alerts for other high-risk events, not only care alerts.
2. Enrol a person straight from a clip, which matches better than a portrait.
3. Learn regular visitors and usual times per camera.
