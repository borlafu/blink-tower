#!/bin/sh
# Runs the tests in app/src/androidTest on a connected x86_64 emulator and keeps screenshots.
set -u
./gradlew --console=plain -Pabi=x86_64 :app:installDebug :app:installDebugAndroidTest || exit 1
mkdir -p build/phone
adb shell am instrument -w io.github.borlafu.blinktower.test/androidx.test.runner.AndroidJUnitRunner \
  | tee build/phone/result.txt
adb logcat -d -s PhoneTest AndroidRuntime > build/phone/log.txt
cat build/phone/log.txt
adb pull /sdcard/Android/data/io.github.borlafu.blinktower/files build/phone/screens
grep -q "^OK (" build/phone/result.txt
