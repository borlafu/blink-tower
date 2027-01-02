# Clip analysis

Blink Tower can look at every motion clip, work out what it shows, and put the
ones that matter at the top of the page. It is off until you set
`INTEL_ENABLED=1`.

## What happens to a clip

1. **Fetch.** New clips are picked up from Blink or from a local folder.
2. **Describe.** Six small still frames go to a hosted vision model (the Claude
   API). It reports people, animals, vehicles, uniforms and behaviour.
3. **Match faces.** If you have enrolled anyone, full-size frames are checked
   against them on your own machine.
4. **Rank.** Fixed rules in `backend/intel/risk.py` turn all that into a risk
   level. The vision model never picks the level.

| What the clip shows | Risk |
| --- | --- |
| Nothing of interest | Info |
| Only animals, or only vehicles | Low |
| Only people you enrolled | Low |
| Mail carrier, courier or service worker | Low by day, medium at night, high in a private zone |
| Someone unknown at an entrance | Medium by day, high at night |
| Someone unknown in a private zone | High |
| Someone unknown on a street camera | Low by day, medium at night |
| Forcing entry, climbing, a weapon, tampering with the camera | Always high |
| Lingering, trying a handle, peering in, taking a parcel, hiding their face | One level higher (not applied when everyone is enrolled) |
| Too dark or blurred to be sure, or analysis failed | At least medium |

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

## What leaves your machine

- **To Anthropic:** up to six frames per clip, at most 960 pixels wide. Claude
  Opus 5.6 requires Anthropic to retain requests for 30 days.
- **Nowhere:** face templates, enrolment photos, full clips and names.

Hosted vision is not used for faces because Claude refuses to identify people
from images. Matching uses OpenCV's YuNet and SFace models, about 39 MB,
downloaded once and checked against a fixed checksum.

Enrolment photos are discarded; only a numeric template is stored, in
`intel_data/intel.db`. Removing a person deletes it. Faces that match nobody are
never stored as templates, though they remain visible in the clips until those
expire after `INTEL_RETENTION_DAYS`.

Face templates are biometric data. Enrol people only with their consent, and
check your local rules on cameras that see the street.

## Cost

With the default model, expect about 3 US cents per clip; with
`INTEL_MODEL=claude-haiku-5-5`, under a tenth of a cent. Both are estimates from
list prices and frame size, not measurements. `INTEL_DAILY_CLIP_LIMIT` (100 by
default) caps how many clips are sent per day. Failed attempts count too.

## Limits to know about

- **This is triage, not an alarm.** It can miss things. Keep Blink's own
  notifications on.
- A printed photo of a family member could fool the face match, and a fake
  uniform could pass by day.
- Small, dark or side-on faces will not match, so family members will sometimes
  show as unknown. A match needs two frames.
- Clips appear after Blink finishes recording plus up to a minute of polling.

## Next steps

1. Push notifications for high-risk events.
2. Enrol a person straight from a clip, which matches better than a portrait.
3. Learn regular visitors and usual times per camera.
