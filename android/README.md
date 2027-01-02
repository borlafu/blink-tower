# Blink Tower for Android (prototype)

Signs in to Blink, downloads your recent motion clips and ranks them by risk, with
the models running on the phone. It works by itself: no Raspberry Pi or computer.

**This is a help for sorting clips, not an alarm.** It only works while it is open.
Keep Blink's own notifications on.

## Install it

You need a 64-bit phone with Android 9 or later.

1. On the phone, open the `app-debug.apk` file you were given, or take
   `blink-tower-apk` from the latest run of the
   [Android app workflow](https://github.com/borlafu/blink-tower/actions/workflows/android.yml)
   (GitHub asks you to sign in, and the file comes inside a zip).
2. Allow your browser or file app to install apps when Android asks.
3. Uninstall the previous build first. Each build is signed with a new test key, so
   Android refuses to update one with another.

## What it does

- Looks at up to 20 clips from the last 3 days, from the cloud or a sync module's USB
  drive. One Blink account at a time.
- Searches 12 frames of each clip for people, animals and vehicles, then matches the
  faces of people you added.
- Ranks with the [same rules](../docs/intelligence.md) as the main app.
- Measures how long a clip takes and what that costs in battery. The test rests for a
  minute, analyses for three, and reports the difference. It does not include
  downloading clips.

Not there yet: background checks, notifications, care alerts, the optional second
model, the camera wall and live view.

## Privacy

- Nothing goes to an AI service. The app talks to Blink, and once to GitHub to
  download the models (about 75 MB, pinned and checksummed).
- Your Blink password is not saved. The sign-in token is encrypted with a key from
  the phone's key store.
- Clips, results and face data stay in the app's private storage and are left out of
  backups. Signing out deletes them.

## Work on it

`core` is plain Kotlin: the Blink connection, detection and the risk rules. `app` is
everything that needs Android.

```bash
cd android
./gradlew :core:test            # no phone, account or model needed
./gradlew :app:installDebug     # needs the Android SDK and a connected phone
./phone-test.sh                 # needs an x86_64 emulator; downloads the models
```

The risk rules exist twice, here and in `backend/intel`. `tests/test_android_rules.py`
writes the cases that both must agree on.

`Blink.kt` is a port of the few calls needed from
[blinkpy](https://github.com/fronzbot/blinkpy) (MIT).
