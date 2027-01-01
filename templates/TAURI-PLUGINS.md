# Tauri 2 plugins: verified usage (read this instead of searching the web or ~/.cargo/registry)

Every line below was compiled on 2026-12-08 (tauri 2.13.0): `cargo clippy -- -D warnings` for macOS/Linux and for
`aarch64-linux-android`, `tsc --noEmit` for the TypeScript, and tauri-build accepted every permission name. Versions
were current then; `cargo add <crate>@2` / `pnpm add <pkg>` pick compatible ones.

## Adding a plugin (three places, always all three)

1. Rust: `cd src-tauri && cargo add tauri-plugin-<name>@2` (several names in one command), then `.plugin(...)` in
   `run()` in `src-tauri/src/lib.rs` (init call in the table).
2. JS: `pnpm add @tauri-apps/plugin-<name>` (several in one command).
3. Permissions: add the ids to `src-tauri/capabilities/default.json` `permissions`. A wrong id fails the build with
   "Permission … not found": copy the ids from this table.

Call plugins from the front end only behind `isTauri()` (from `@tauri-apps/api/core`) with a browser fallback (the
online preview runs the front end in a plain browser; see CLAUDE.md).

| Need | Rust crate / init in `run()` | Permissions | JS (`@tauri-apps/plugin-…`) |
|---|---|---|---|
| Open/save file dialogs, alerts, confirm | `tauri-plugin-dialog` / `.plugin(tauri_plugin_dialog::init())` | `dialog:default` | `import { open, save, ask, confirm, message } from "@tauri-apps/plugin-dialog"` — `await open({ multiple: false, filters: [{ name: "CSV", extensions: ["csv"] }] })`, `await save({ defaultPath: "export.csv" })`, `await ask("删除？", { title: "确认", kind: "warning" })` |
| Key-value settings / small data | `tauri-plugin-store` / `.plugin(tauri_plugin_store::Builder::new().build())` | `store:default` | `import { load } from "@tauri-apps/plugin-store"` — `const s = await load("settings.json", { defaults: {}, autoSave: true }); await s.set("k", v); await s.get<T>("k")` |
| Files | `tauri-plugin-fs` / `.plugin(tauri_plugin_fs::init())` | `fs:default` plus a scope, e.g. `fs:allow-appdata-read-recursive`, `fs:allow-appdata-write-recursive`, `fs:allow-document-read-recursive`, `fs:allow-document-write-recursive` | `import { readTextFile, writeTextFile, mkdir, exists, BaseDirectory } from "@tauri-apps/plugin-fs"` — `await writeTextFile("notes.txt", text, { baseDir: BaseDirectory.AppData })` (create the dir first: `mkdir("", { baseDir: BaseDirectory.AppData, recursive: true })`). A path the user picked with the dialog is readable without extra scope. |
| HTTP to other sites (no CORS) | `tauri-plugin-http` / `.plugin(tauri_plugin_http::init())` | `{ "identifier": "http:default", "allow": [{ "url": "https://api.example.com/*" }] }` (list every host) | `import { fetch } from "@tauri-apps/plugin-http"` — same API as `window.fetch` |
| System notifications | `tauri-plugin-notification` / `.plugin(tauri_plugin_notification::init())` | `notification:default` | `import { isPermissionGranted, requestPermission, sendNotification } from "@tauri-apps/plugin-notification"` — `let ok = await isPermissionGranted(); if (!ok) ok = (await requestPermission()) === "granted"; if (ok) sendNotification({ title, body })`. A timer that must notify: keep the timer in the app (end time in the store, recompute on start) and send when it fires; do **not** write a native Android plugin for this. |
| Open a URL / file in the default app | `tauri-plugin-opener` (already in the template) | `opener:default` | `import { openUrl, openPath, revealItemInDir } from "@tauri-apps/plugin-opener"` |
| OS / platform info | `tauri-plugin-os` / `.plugin(tauri_plugin_os::init())` | `os:default` | `import { platform, type, arch, locale } from "@tauri-apps/plugin-os"` — `platform()` is synchronous: `"windows" \| "macos" \| "linux" \| "android" \| "ios"` |
| Clipboard | `tauri-plugin-clipboard-manager` / `.plugin(tauri_plugin_clipboard_manager::init())` | `clipboard-manager:allow-read-text`, `clipboard-manager:allow-write-text` (its `default` grants nothing) | `import { writeText, readText } from "@tauri-apps/plugin-clipboard-manager"` |
| SQLite from JS | `cargo add tauri-plugin-sql@2 --features sqlite` / `.plugin(tauri_plugin_sql::Builder::new().build())` | `sql:default`, `sql:allow-execute` | `import Database from "@tauri-apps/plugin-sql"` — `const db = await Database.load("sqlite:app.db"); await db.execute("INSERT INTO t (name) VALUES ($1)", [name]); await db.select<Row[]>("SELECT * FROM t")` |
| SQLite in Rust | `cargo add rusqlite --features bundled`; open `app.path().app_data_dir()?.join("data.db")` (`use tauri::Manager;`) inside a `#[tauri::command]` returning `Result<_, String>` | — (your own command) | `invoke<T>("command_name", { … })` |
| Global shortcut (desktop only) | `cargo add tauri-plugin-global-shortcut@2 --target 'cfg(not(any(target_os = "android", target_os = "ios")))'` / `#[cfg(desktop)]` `.plugin(tauri_plugin_global_shortcut::Builder::new().build())` | in a desktop-only capability (below): `global-shortcut:allow-register`, `global-shortcut:allow-unregister`, `global-shortcut:allow-is-registered` | `import { register } from "@tauri-apps/plugin-global-shortcut"` — `await register("CommandOrControl+Shift+K", (e) => { if (e.state === "Pressed") … })` |
| Launch at login (desktop only) | same target line with `tauri-plugin-autostart@2` / `#[cfg(desktop)]` `.plugin(tauri_plugin_autostart::init(tauri_plugin_autostart::MacosLauncher::LaunchAgent, None))` | desktop capability: `autostart:allow-enable`, `autostart:allow-disable`, `autostart:allow-is-enabled` | `import { enable, disable, isEnabled } from "@tauri-apps/plugin-autostart"` |
| Location (Android/iOS only) | `cargo add tauri-plugin-geolocation@2 --target 'cfg(any(target_os = "android", target_os = "ios"))'` / `#[cfg(mobile)]` `.plugin(tauri_plugin_geolocation::init())` | mobile capability: `geolocation:allow-check-permissions`, `geolocation:allow-request-permissions`, `geolocation:allow-get-current-position` | `import { getCurrentPosition, checkPermissions, requestPermissions } from "@tauri-apps/plugin-geolocation"` — `let p = await checkPermissions(); if (p.location !== "granted") p = await requestPermissions(["location"]); const pos = await getCurrentPosition()` |

Platform-only plugins: put the crate under the `--target` shown, register it under `#[cfg(desktop)]` / `#[cfg(mobile)]`
(rebind: `let builder = tauri::Builder::default()…; #[cfg(desktop)] let builder = builder.plugin(…);`), and list its
permissions in a separate capability file that names the platforms, e.g. `src-tauri/capabilities/desktop.json`:

```json
{ "identifier": "desktop", "platforms": ["linux", "macOS", "windows"], "windows": ["main"],
  "permissions": ["global-shortcut:allow-register"] }
```

(`"platforms": ["android", "iOS"]` for mobile.) In the front end, check `platform()` before calling them.

## Export and restore on Android (save dialog + fs write)

Checked against the sources of tauri 2.13, tauri-plugin-dialog 2.9.0 and tauri-plugin-fs 2.8.0 (not compiled in a
project): on Android `save()` / `open()` return `content://` URIs, `plugin-fs` reads and writes those URIs through the
ContentResolver (no fs scope needed), and `save()` resolves `null` when the user cancels. `downloadDir()` and
`BaseDirectory.Download` on Android point at the app's own folder `Android/data/<id>/files/Download`, which does not
exist until created: a write there fails with `No such file or directory (os error 2)`. Do not export to those.

Capabilities (`src-tauri/capabilities/default.json`, in addition to `core:default`):
`"dialog:default"`, `"fs:allow-write-text-file"`, `"fs:allow-write-file"`, `"fs:allow-read-text-file"`.
Plugins: `cd src-tauri && cargo add tauri-plugin-dialog@2 tauri-plugin-fs@2`, `.plugin(tauri_plugin_dialog::init())`
and `.plugin(tauri_plugin_fs::init())` in `run()`; `pnpm add @tauri-apps/plugin-dialog @tauri-apps/plugin-fs`.

```ts
import { save, open } from "@tauri-apps/plugin-dialog";
import { writeTextFile, readTextFile } from "@tauri-apps/plugin-fs";
import { isTauri } from "@tauri-apps/api/core";

// Returns true when saved, false when the user cancelled.
export async function exportText(fileName: string, text: string): Promise<boolean> {
  if (!isTauri()) { // browser preview: download link
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "application/json" }));
    a.download = fileName;
    a.click();
    URL.revokeObjectURL(a.href);
    return true;
  }
  const target = await save({ defaultPath: fileName, filters: [{ name: "JSON", extensions: ["json"] }] });
  if (!target) return false; // cancelled
  await writeTextFile(target, text); // target is a content:// URI on Android: no path joining, no std::fs
  return true;
}

// Returns the file text, or null when cancelled.
export async function importText(): Promise<string | null> {
  if (!isTauri()) return null; // browser preview: use <input type="file"> instead
  const picked = await open({ multiple: false, filters: [{ name: "JSON", extensions: ["json"] }] });
  if (!picked) return null;
  return readTextFile(picked);
}
```

In Rust, a command that only builds the content returns it (`Result<String, String>`); it does not write the file.

## System abilities: use what the OS has, the user installs nothing

Unless `REQUEST.md` names a library or a tool, every ability comes from the operating system through Rust. The app never
tells the user to install a driver, a browser extension, a command-line tool or another app to make a feature work (no
BlackHole / VB-Cable, no `brew install`, no ffmpeg or sox on the user's machine).

| Need | macOS | Windows | Crate |
|---|---|---|---|
| Record the microphone | CoreAudio | WASAPI | `cpal` + `hound` (WAV), code below |
| Play sound | CoreAudio | WASAPI | `<audio>` in the page, or `rodio` |
| Record what the computer plays | ScreenCaptureKit (13+) | WASAPI loopback: an input stream on the default **output** device | `screencapturekit` / `cpal` |
| Screenshot, screen recording | ScreenCaptureKit | Windows.Graphics.Capture, Media Foundation | **copy the verified files below** |
| Read text aloud | AVSpeechSynthesizer | SAPI / WinRT | `speechSynthesis` in the page, or `tts` |
| Text in a picture (OCR) | Vision | Windows.Media.Ocr | **in the same files** |

Only the microphone code and the screen code below were compiled and run here; for the other rows check the crate's current API first. Platform crates go
under `[target.'cfg(target_os = "…")'.dependencies]`. The online preview has none of this: behind `isTauri()`, with sample data.
Android records its screen as well: "Screen recording on Android" below.

### macOS permissions (without them the feature fails silently)

The Mac app is signed with the hardened runtime: with no entitlement in the signature macOS refuses the microphone, camera
or location **without asking the user** (log: `requires entitlement com.apple.security.device.audio-input but it is
missing`). Whenever the app uses one of these, write both files and point `tauri.conf.json` at the first:
`"bundle": { "macOS": { "entitlements": "Entitlements.plist" } }`. `src-tauri/Info.plist` is merged by Tauri by itself.

| Uses | `src-tauri/Entitlements.plist` (`<true/>`) | `src-tauri/Info.plist` (a sentence that says why, in the user's language) |
|---|---|---|
| Microphone | `com.apple.security.device.audio-input` | `NSMicrophoneUsageDescription` |
| Speech to text | the microphone's | the microphone's + `NSSpeechRecognitionUsageDescription` |
| Camera | `com.apple.security.device.camera` | `NSCameraUsageDescription` |
| Location | `com.apple.security.personal-information.location` | `NSLocationUsageDescription`, `NSLocationWhenInUseUsageDescription` |
| Bluetooth | `com.apple.security.device.bluetooth` | `NSBluetoothAlwaysUsageDescription` |
| Calendars, reminders | `com.apple.security.personal-information.calendars` | `NSCalendarsFullAccessUsageDescription`, `NSRemindersFullAccessUsageDescription` |
| Contacts | `com.apple.security.personal-information.addressbook` | `NSContactsUsageDescription` |
| Photos | `com.apple.security.personal-information.photos-library` | `NSPhotoLibraryUsageDescription` |
| Controlling other apps (AppleScript) | `com.apple.security.automation.apple-events` | `NSAppleEventsUsageDescription` |

Declare only what the app uses. The factory adds a missing one when it packs the Mac app (`scripts/mac-perms.py`), but the
user's source needs them too. Screen recording and accessibility have no declaration: the user switches them on in System
Settings, so say that in the app with a button to `x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture`
(`?Privacy_Accessibility`). When access is refused, show a message and that button, never an empty recording.

### Tray icon (Mac menu bar, Windows notification area)

The app icon there is wrong: a colored square among the Mac's black-and-white glyphs. Draw a glyph of its own:

- **Mac**: `icons/tray-mac.png`, 44×44, black on transparent (the shape is in the alpha channel), one simple line or solid
  glyph about 32 px high with nothing behind it, set with `icon_templated`: the system colors it for a light or dark bar.
  A state (recording…) is another glyph (`set_icon_templated(Some(icon))`) or `set_title(Some("00:12"))`, not a red
  square. (`icon_as_template` / `set_icon_as_template` are deprecated since 2.13 and fail clippy.)
- **Windows**: `icons/tray-win.png`, 32×32, the app's main color, a glyph that reads at 16 px and on light and dark taskbars.
- Feature `tray-icon` of `tauri` (and `image-png`). Left click shows / hides the window on Windows and opens the menu on a Mac.

```rust
#[cfg(target_os = "macos")]
let icon = tauri::include_image!("icons/tray-mac.png");
#[cfg(not(target_os = "macos"))]
let icon = tauri::include_image!("icons/tray-win.png");
tauri::tray::TrayIconBuilder::with_id("main")
    .icon_templated(icon) // a plain icon on Windows
    .tooltip("App name")
    .menu(&menu)
    .show_menu_on_left_click(cfg!(target_os = "macos"))
    .build(app)?;
```

### Screenshot, screen recording, text in a picture (run on macOS 27 and Windows Server 2025)

`../templates/screen-capture/` has all three for both systems: `screen.rs` (the commands and the Mac) and `screen_windows.rs`. A sharp
PNG of the main screen without the app's own windows, an MP4 (H.264, 30 fps, the computer's sound, the microphone), and the lines
of text of a picture, offline. Copy them, do not write your own; keep only what the app uses. Same commands on both systems.

1. `cp ../templates/screen-capture/*.rs src-tauri/src/` (Mac only: just `screen.rs`, and delete its two lines for `windows`);
   `pub mod screen;` in `lib.rs`, `.manage(screen::Screen::default())` and
   `generate_handler![screen::screen_allowed, screen::take_screenshot, screen::start_screen_recording, screen::stop_screen_recording, screen::read_text]`.
2. `src-tauri/Cargo.toml` (`screencapturekit` exactly this version, the one PPDesk ships with):
   ```toml
   [target.'cfg(target_os = "macos")'.dependencies]
   screencapturekit = { version = "=12.0.0", features = ["macos_15_0"] }
   objc2 = "0.6"
   objc2-foundation = "0.3"
   objc2-vision = "0.3"

   [target.'cfg(windows)'.dependencies]
   cpal = "0.18"
   png = "0.18"
   windows = { version = "0.62", features = ["Foundation", "Foundation_Collections", "Globalization", "Graphics_Capture", "Graphics_DirectX", "Graphics_DirectX_Direct3D11", "Graphics_Imaging", "Media_Ocr", "Storage", "Storage_Streams", "Win32_Foundation", "Win32_Graphics_Direct3D", "Win32_Graphics_Direct3D11", "Win32_Graphics_Dxgi", "Win32_Graphics_Dxgi_Common", "Win32_Graphics_Gdi", "Win32_Media_MediaFoundation", "Win32_System_Com", "Win32_System_WinRT", "Win32_System_WinRT_Direct3D11", "Win32_System_WinRT_Graphics_Capture", "Win32_UI_WindowsAndMessaging"] }
   ```
3. Mac, `src-tauri/build.rs`, before `tauri_build::build()`. **Without it the app builds and then quits at the start**
   (`Library not loaded: @rpath/libswift_Concurrency.dylib`), and no check on Linux can show that:
   ```rust
   if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("macos") {
       println!("cargo:rustc-link-arg=-Wl,-rpath,/usr/lib/swift");
   }
   ```
4. Mac, `tauri.conf.json`: `"bundle": { "macOS": { "minimumSystemVersion": "14.0" } }`. Recording needs macOS 15 (the command says so on
   14). Windows: 10 (1903) or newer. Write both in the README.
5. Mac permission: the user switches the app on in System Settings → Privacy & Security → Screen & System Audio Recording, and opens it
   again. Call `screen_allowed` when the user starts the feature, not at launch; on `false` show that sentence and the button to the settings (below
   in "macOS permissions"). With `mic` also the microphone's entitlement and usage text. Windows asks for nothing: never show
   Mac sentences there.
6. Text recognition needs no permission. On a Mac its first use in an app takes 10 to 15 seconds (macOS loads the model), later
   ones about a second: show 「识别中…」 and keep the window usable. Windows reads the languages that it has a pack for; a Chinese
   Windows has Chinese. Without one the command says where to add it: show that text.
   (Run with the English pack only; Chinese on Windows is not tested yet: ask the user to check it.)
7. In the page: `convertFileSrc(path)` shows the picture or video (`tauri` feature `protocol-asset`; `app.security.assetProtocol` enabled with the scope `$APPDATA/captures/*`, and
   `asset: http://asset.localhost` in the CSP's `img-src` and a new `media-src 'self'`). Listen to `screen-recording-ended`: the
   recording can also end by itself (menu bar of the Mac, screen unplugged). Windows draws a yellow frame around the screen while it is
   recorded; it is not in the file: say so next to the button, it is no fault.

### Screen recording on Android (run on Android 16)

`../templates/screen-capture/tauri-plugin-screen-rec/` is a finished local plugin: the whole screen as an MP4 (H.264, 30 fps, AAC) while
the user is in other apps too, with what the phone plays and/or the microphone, the notification that Android demands, a copy in the gallery.
Copy it, do not write your own; a phone can record its screen, so never leave it out or send the user to a computer for it.

1. `cp -r ../templates/screen-capture/tauri-plugin-screen-rec src-tauri/`; in `src-tauri/Cargo.toml` `[dependencies]`
   `tauri-plugin-screen-rec = { path = "tauri-plugin-screen-rec" }`; in `lib.rs` `.plugin(tauri_plugin_screen_rec::init())`. Service and
   permissions are in the plugin's own manifest: nothing to add to the app's.
2. `src-tauri/capabilities/screen-rec.json`:
   `{ "identifier": "screen-rec", "windows": ["main"], "platforms": ["android"], "permissions": ["screen-rec:default"] }`
3. In the page, on Android only (Windows and Mac: the commands above):
   ```ts
   import { addPluginListener, invoke } from "@tauri-apps/api/core";
   await addPluginListener("screen-rec", "ended", (r: { path: string | null; error: string | null }) => show(r)); // once, at the start
   await invoke("plugin:screen-rec|start", { sound: true, mic: false, gallery: true }); // resolves when it records
   await invoke("plugin:screen-rec|stop"); // { path }
   ```
   `start` asks for everything itself: sound, notification, then the system's own question, which comes **every time** (Android's rule; say so
   next to the button, it cannot be skipped). A refusal rejects with a sentence for the user.
4. The user mostly stops it from outside the app (a tap on the notification, or the red chip in the status bar), so the page has to follow
   `ended`, not only its own button. Play the file with `convertFileSrc(path)`, set up as in step 7 above.
5. The phone's sound needs Android 10; below that offer the microphone only. Apps may forbid being recorded (music and video services: silence;
   banking, passwords: a black picture): say so in the README, it is no fault. Turning the phone keeps the picture's size, with black bars.
6. A native Android project (Kotlin): `ScreenRecordService.kt` has no Tauri in it. Copy it with the manifest's lines, and do in the activity what
   `ScreenRecPlugin.kt` does (permissions, `createScreenCaptureIntent`, `ScreenRecordService.start`).
(The picture, the phone's sound, both ways to stop and a minute's recording were checked; the microphone was only opened, in an emulator.)

### Recording the microphone (compiled: cpal 0.18.2, hound 3.5.1, clippy clean on macOS)

`cd src-tauri && cargo add cpal hound`; in `run()`: `.manage(recorder::Recorder::default())` and
`tauri::generate_handler![recorder::start_recording, recorder::stop_recording]`. On Android use a Kotlin plugin
(`MediaRecorder`, `RECORD_AUDIO` asked for at run time) instead.

```rust
//! Microphone recording through the system's own audio (cpal: CoreAudio on macOS, WASAPI on Windows). WAV file out.
use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use std::path::PathBuf;
use std::sync::mpsc::{Sender, channel};
use std::sync::{Arc, Mutex};
use tauri::Manager;

type Writer = Arc<Mutex<Option<hound::WavWriter<std::io::BufWriter<std::fs::File>>>>>;

/// The running recording: a message on `stop` ends it, `done` answers with the file or the error.
struct Running {
    stop: Sender<()>,
    done: std::sync::mpsc::Receiver<Result<PathBuf, String>>,
}

#[derive(Default)]
pub struct Recorder(Mutex<Option<Running>>);

fn put<T: cpal::SizedSample>(w: &Writer, data: &[T])
where
    f32: cpal::FromSample<T>,
{
    if let Ok(mut g) = w.lock()
        && let Some(w) = g.as_mut()
    {
        for s in data {
            let v: f32 = cpal::Sample::from_sample(*s);
            let _ = w.write_sample((v.clamp(-1.0, 1.0) * i16::MAX as f32) as i16);
        }
    }
}

// A cpal stream stays on the thread that made it, so one thread owns it from start to stop.
fn record(path: PathBuf, ready: &Sender<Result<(), String>>, stop: std::sync::mpsc::Receiver<()>) -> Result<PathBuf, String> {
    let dev = cpal::default_host().default_input_device().ok_or("没有找到麦克风")?;
    let cfg = dev.default_input_config().map_err(|e| e.to_string())?;
    let spec = hound::WavSpec {
        channels: cfg.channels(),
        sample_rate: cfg.config().sample_rate,
        bits_per_sample: 16,
        sample_format: hound::SampleFormat::Int,
    };
    let w: Writer = Arc::new(Mutex::new(Some(hound::WavWriter::create(&path, spec).map_err(|e| e.to_string())?)));
    let (a, err) = (w.clone(), |e| eprintln!("microphone: {e}"));
    let c = cfg.config();
    let stream = match cfg.sample_format() {
        cpal::SampleFormat::F32 => dev.build_input_stream(c, move |d: &[f32], _: &_| put(&a, d), err, None),
        cpal::SampleFormat::I16 => dev.build_input_stream(c, move |d: &[i16], _: &_| put(&a, d), err, None),
        cpal::SampleFormat::U16 => dev.build_input_stream(c, move |d: &[u16], _: &_| put(&a, d), err, None),
        cpal::SampleFormat::I32 => dev.build_input_stream(c, move |d: &[i32], _: &_| put(&a, d), err, None),
        f => return Err(format!("不支持的录音格式 {f}")),
    }
    .map_err(|e| e.to_string())?;
    stream.play().map_err(|e| e.to_string())?;
    let _ = ready.send(Ok(()));
    let _ = stop.recv();
    drop(stream);
    if let Some(w) = w.lock().map_err(|e| e.to_string())?.take() {
        w.finalize().map_err(|e| e.to_string())?;
    }
    Ok(path)
}

#[tauri::command]
pub fn start_recording(app: tauri::AppHandle, state: tauri::State<Recorder>) -> Result<(), String> {
    let mut g = state.0.lock().map_err(|e| e.to_string())?;
    if g.is_some() {
        return Err("正在录音".into());
    }
    let dir = app.path().app_data_dir().map_err(|e| e.to_string())?.join("recordings");
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let ms = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_err(|e| e.to_string())?.as_millis();
    let path = dir.join(format!("{ms}.wav"));
    let ((stop, stop_rx), (done_tx, done), (ready_tx, ready)) = (channel(), channel(), channel());
    std::thread::spawn(move || {
        let r = record(path, &ready_tx, stop_rx);
        if let Err(e) = &r {
            let _ = ready_tx.send(Err(e.clone()));
        }
        let _ = done_tx.send(r);
    });
    ready.recv().map_err(|e| e.to_string())??;
    *g = Some(Running { stop, done });
    Ok(())
}

/// Ends the recording and returns the WAV file's path.
#[tauri::command]
pub fn stop_recording(state: tauri::State<Recorder>) -> Result<PathBuf, String> {
    let run = state.0.lock().map_err(|e| e.to_string())?.take().ok_or("没有在录音")?;
    let _ = run.stop.send(());
    run.done.recv().map_err(|e| e.to_string())?
}
```
