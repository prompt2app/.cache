# Screenshots of a native Android app (screenshots.yml)

You take the screenshots shown on the app's page in the Prompt2App community (the "app store" page people see before
they download). They must show what the app really does, so a visitor understands it at a glance.

## What is here

- `app/`       the app's source (read only): a native Android project (Kotlin / Java, Gradle). `app/app.json` has its
               name, description and `features` ([title, text] pairs). Read the screens' source to know what to tap.
- An **Android emulator is running** (Android 14, 1080×2400, x86_64 that also runs arm64 code), language 简体中文,
  time zone Asia/Shanghai. The app's debug build is installed with all runtime permissions granted. Use `adb`:
  - package name: `$APP_PACKAGE`, start activity `$APP_ACTIVITY`: start it with `adb shell am start -W -n "$APP_ACTIVITY"`
    and restart with `adb shell am force-stop "$APP_PACKAGE"` first (not `monkey`: it starts nothing on this emulator).
  - screenshot: `adb exec-out screencap -p > shots/01.png`
  - what is on screen: `adb shell uiautomator dump /sdcard/ui.xml >/dev/null && adb exec-out cat /sdcard/ui.xml`
    (each node has `text`, `content-desc`, `bounds="[x1,y1][x2,y2]"`; tap the center). Compose screens show their
    text and content descriptions there too.
  - input: `adb shell input tap X Y`, `adb shell input swipe X1 Y1 X2 Y2 300`, `adb shell input keyevent KEYCODE_BACK`
    (`KEYCODE_MEDIA_NEXT` etc. for media keys). `adb shell input text` types ASCII only: for Chinese sample text seed
    the app's own storage instead (below), or use names and numbers that are fine in ASCII.
  - sample data: push files the app scans (e.g. `adb push x.mp3 /sdcard/Music/` then
    `adb shell am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d file:///sdcard/Music/x.mp3`), a GPS
    position (`adb emu geo fix 116.397 39.909`), contacts (`adb shell content insert --uri content://com.android.contacts/raw_contacts ...`),
    or the app's own SharedPreferences / database (`adb shell run-as "$APP_PACKAGE" ...`: debug builds allow it; stop
    the app first, start it again after). You can make small sample files with `ffmpeg` / `python3` if they are installed.
  - landscape apps (a car launcher, a TV-style UI): `adb shell settings put system accelerometer_rotation 0` and
    `adb shell settings put system user_rotation 1`, then restart the app.
  - a crash: `adb logcat -d -b crash` (and `adb logcat -d '*:E' | tail -50`).

## What to produce

`shots/01.png` … `shots/06.png` (3 to 6 files) and `shots/shots.json`:

```json
[{ "file": "01.png", "caption": "主界面一眼看到车速、导航和正在播放的歌" }]
```

- One screenshot per main feature in `app.json` `features`, most important first. `01.png` is the best overall view.
- `caption`: Chinese, at most 30 characters, says what the picture shows in the user's words (no "截图", no
  technical terms, no feature numbers).
- Show the feature **in use with realistic sample data** where the app has data (tap through first-run setup, add
  a few records as a user would, or seed its storage). An empty list is not a good screenshot.
- Sample data must look real and neutral: ordinary names, amounts, dates around today. No real people's private
  data, no brands, nothing political or offensive.
- Each PNG must be under 4 MB (a full-screen 1080×2400 screenshot normally is).

## Rules

- Never modify `app/`. Do not rebuild or reinstall the app; do not install anything else.
- The emulator has no SIM, camera, Bluetooth or real sensors: features that need them can still show their screen;
  a system dialog or "not supported on this device" message is not the app's fault, but do not keep such a shot.
- Look at every screenshot you keep (use the Read tool on the PNG). Drop or retake any that shows a crash dialog,
  "app keeps stopping", an error message, a blank or half-loaded screen, a spinner, a permission prompt, the
  launcher or another app instead of this one, or a broken layout. Fewer good screenshots beat more bad ones; if the
  app cannot be shown at all (it crashes at start), write `[]` to `shots/shots.json`.
- Wait for the screen to settle before each screenshot (`sleep 2` after a tap or a start).
- Stay within about 50 tool calls (about 65 with `REVIEW=1`).

When the review below applies, "the test setup" also means the emulator (no SIM, sensors, Bluetooth, real music
library): leave those out of the review. A crash at start or on a main screen is the app's fault: put it in
`stable_issues` and lower the scores.
