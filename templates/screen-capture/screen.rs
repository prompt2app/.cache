//! Screenshot, screen recording (MP4) and text recognition with what macOS and Windows have built in. Nothing to install.
use std::path::PathBuf;
use std::sync::Mutex;
use tauri::{Emitter, Manager};

#[derive(Default)]
pub struct Screen(Mutex<Option<sys::Recording>>);

fn new_file(app: &tauri::AppHandle, ext: &str) -> Result<PathBuf, String> {
    let dir = app.path().app_data_dir().map_err(|e| e.to_string())?.join("captures");
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let ms = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_err(|e| e.to_string())?.as_millis();
    Ok(dir.join(format!("{ms}.{ext}")))
}

// `async`: these calls wait for the system and must not block the window's thread.

/// False: not allowed yet (only on a Mac). macOS has then shown its question (only ever once): show the settings button.
#[tauri::command(async)]
pub fn screen_allowed() -> bool {
    sys::allowed()
}

/// The main screen without this app's own windows, as a PNG.
#[tauri::command(async)]
pub fn take_screenshot(app: tauri::AppHandle) -> Result<PathBuf, String> {
    let path = new_file(&app, "png")?;
    sys::screenshot(&path)?;
    Ok(path)
}

/// Records the main screen; `sound`: what the computer plays, `mic`: the microphone. The event `screen-recording-ended`
/// (an error text or null) also comes when the user ends it from the menu bar: call `stop_screen_recording` then too.
#[tauri::command(async)]
pub fn start_screen_recording(app: tauri::AppHandle, state: tauri::State<Screen>, sound: bool, mic: bool) -> Result<(), String> {
    let mut g = state.0.lock().map_err(|e| e.to_string())?;
    if g.is_some() {
        return Err("正在录屏".into());
    }
    let path = new_file(&app, "mp4")?;
    *g = Some(sys::start(path, sound, mic, move |error| {
        let _ = app.emit("screen-recording-ended", error);
    })?);
    Ok(())
}

/// Ends the recording and returns the MP4's path once the file is complete.
#[tauri::command(async)]
pub fn stop_screen_recording(state: tauri::State<Screen>) -> Result<PathBuf, String> {
    let rec = state.0.lock().map_err(|e| e.to_string())?.take().ok_or("没有在录屏")?;
    rec.stop()
}

/// The lines of text in a picture (PNG, JPEG, HEIC …), from top to bottom. Works offline.
#[tauri::command(async)]
pub fn read_text(path: PathBuf) -> Result<Vec<String>, String> {
    sys::read_text(&path)
}

#[cfg(target_os = "macos")]
pub mod sys {
    use objc2::{AnyThread, rc::Retained};
    use objc2_foundation::{NSArray, NSDictionary, NSString, NSURL};
    use objc2_vision::{VNImageRequestHandler, VNRecognizeTextRequest, VNRequest, VNRequestTextRecognitionLevel};
    use screencapturekit::prelude::*;
    use screencapturekit::recording_output::{
        RecordingCallbacks, SCRecordingOutput, SCRecordingOutputCodec, SCRecordingOutputConfiguration, SCRecordingOutputFileType,
    };
    use screencapturekit::screenshot_manager::{CGImageExt, ImageFormat, SCScreenshotManager};
    use screencapturekit::shareable_content::SCShareableContentInfo;
    use std::path::{Path, PathBuf};
    use std::sync::mpsc::{Receiver, channel};
    use std::time::Duration;

    #[link(name = "CoreGraphics", kind = "framework")]
    unsafe extern "C" {
        fn CGPreflightScreenCaptureAccess() -> bool;
        fn CGRequestScreenCaptureAccess() -> bool;
    }

    pub fn allowed() -> bool {
        // SAFETY: two plain C functions without arguments (macOS 10.15+)
        unsafe { CGPreflightScreenCaptureAccess() || CGRequestScreenCaptureAccess() }
    }

    /// The main screen without this app's windows, and its size in real pixels.
    fn main_screen() -> Result<(SCContentFilter, u32, u32), String> {
        if !allowed() {
            return Err("需要「屏幕录制」权限：请在 系统设置 → 隐私与安全性 → 屏幕与系统录音 里打开本软件，再重新打开它".into());
        }
        let content = SCShareableContent::get().map_err(|e| e.to_string())?;
        let display = content.displays().into_iter().next().ok_or("没有找到屏幕")?;
        let me = std::process::id() as i32;
        let apps: Vec<_> = content.applications().into_iter().filter(|a| a.process_id() == me).collect();
        let filter = SCContentFilter::create()
            .with_display(&display)
            .with_excluding_applications(&apps.iter().collect::<Vec<_>>(), &[])
            .build()
            .map_err(|e| e.to_string())?;
        // Points × scale: without it a Retina screen comes out at half its sharpness.
        let (w, h) = SCShareableContentInfo::for_filter(&filter).map_or((display.width(), display.height()), |i| i.pixel_size());
        Ok((filter, w, h))
    }

    pub fn screenshot(path: &Path) -> Result<(), String> {
        let (filter, w, h) = main_screen()?;
        let cfg = SCStreamConfiguration::new().with_width(w).with_height(h).with_pixel_format(PixelFormat::BGRA).with_shows_cursor(false);
        let image = SCScreenshotManager::capture_image(&filter, &cfg).map_err(|e| e.to_string())?;
        image.save(&path.to_string_lossy(), ImageFormat::Png).map_err(|e| e.to_string())
    }

    pub struct Recording {
        stream: SCStream,
        ended: Receiver<Option<String>>,
        path: PathBuf,
    }

    pub fn start(path: PathBuf, sound: bool, mic: bool, on_end: impl Fn(Option<String>) + Send + Sync + 'static) -> Result<Recording, String> {
        if !SCRecordingOutput::is_available() {
            return Err("录屏需要 macOS 15 或更新的系统".into());
        }
        let (filter, w, h) = main_screen()?;
        // H.264 takes even sizes up to 4096 × 2304.
        let (w, h) = (f64::from(w), f64::from(h));
        let k = (4096.0 / w).min(4096.0 / h).min(4096.0 * 2304.0 / (w * h)).min(1.0);
        let even = |v: f64| ((v * k) as u32 / 2 * 2).max(2);
        let cfg = SCStreamConfiguration::new()
            .with_width(even(w))
            .with_height(even(h))
            .with_minimum_frame_interval(&CMTime::new(1, 30))
            .with_pixel_format(PixelFormat::BGRA)
            .with_queue_depth(6)
            .with_shows_cursor(true)
            .with_captures_audio(sound)
            .with_excludes_current_process_audio(true)
            .with_sample_rate(48000)
            .with_channel_count(2)
            .with_captures_microphone(mic)
            .map_err(|e| e.to_string())?;
        let (tx, ended) = channel();
        let (tx2, end) = (tx.clone(), std::sync::Arc::new(on_end));
        let end2 = end.clone();
        let callbacks = RecordingCallbacks::new()
            .on_finish(move || {
                let _ = tx.send(None);
                end(None);
            })
            .on_fail(move |e| {
                let _ = tx2.send(Some(e.clone()));
                end2(Some(e));
            });
        let out = SCRecordingOutputConfiguration::new()
            .map_err(|e| e.to_string())?
            .with_output_url(&path)
            .map_err(|e| e.to_string())?
            .with_video_codec(SCRecordingOutputCodec::H264)
            .with_output_file_type(SCRecordingOutputFileType::MP4);
        let out = SCRecordingOutput::new_with_delegate(&out, callbacks).ok_or("无法创建录屏文件")?;
        let stream = SCStream::new(&filter, &cfg).map_err(|e| e.to_string())?;
        stream.add_recording_output(&out).map_err(|e| e.to_string())?;
        stream.start_capture().map_err(|e| e.to_string())?;
        Ok(Recording { stream, ended, path })
    }

    impl Recording {
        pub fn stop(self) -> Result<PathBuf, String> {
            // An error here means that it had ended already (menu bar, screen unplugged): the file is there all the same.
            let _ = self.stream.stop_capture();
            // The MP4 can be opened only after the system says that it is finished.
            match self.ended.recv_timeout(Duration::from_secs(20)) {
                Ok(None) => Ok(self.path),
                Ok(Some(e)) => Err(format!("录屏没有保存成功：{e}")),
                Err(_) => Err("录屏没有保存成功".into()),
            }
        }
    }

    pub fn read_text(path: &Path) -> Result<Vec<String>, String> {
        if !path.is_file() {
            return Err("找不到这张图片".into());
        }
        let url = NSURL::from_file_path(path).ok_or("图片路径不对")?;
        let req = VNRecognizeTextRequest::new();
        req.setRecognitionLevel(VNRequestTextRecognitionLevel::Accurate);
        req.setUsesLanguageCorrection(true);
        let langs = ["zh-Hans", "zh-Hant", "en-US", "ja-JP", "ko-KR"].map(NSString::from_str);
        req.setRecognitionLanguages(&NSArray::from_retained_slice(&langs));
        let base: Retained<VNRequest> = Retained::into_super(Retained::into_super(req.clone()));
        // SAFETY: an empty options dictionary is valid
        let handler = unsafe { VNImageRequestHandler::initWithURL_options(VNImageRequestHandler::alloc(), &url, &NSDictionary::new()) };
        handler.performRequests_error(&NSArray::from_retained_slice(&[base])).map_err(|e| e.localizedDescription().to_string())?;
        let found = req.results().map(|r| r.to_vec()).unwrap_or_default();
        Ok(found.iter().filter_map(|o| o.topCandidates(1).firstObject()).map(|t| t.string().to_string()).collect())
    }
}

#[cfg(windows)]
#[path = "screen_windows.rs"]
pub mod sys;

/// Only so that the factory can compile the app on Linux.
#[cfg(not(any(target_os = "macos", windows)))]
pub mod sys {
    use std::path::{Path, PathBuf};
    const NO: &str = "这个功能支持 Mac 和 Windows";

    pub struct Recording;
    pub fn allowed() -> bool {
        true
    }
    pub fn screenshot(_path: &Path) -> Result<(), String> {
        Err(NO.into())
    }
    pub fn start(_path: PathBuf, _sound: bool, _mic: bool, _on_end: impl Fn(Option<String>) + Send + Sync + 'static) -> Result<Recording, String> {
        Err(NO.into())
    }
    impl Recording {
        pub fn stop(self) -> Result<PathBuf, String> {
            Err(NO.into())
        }
    }
    pub fn read_text(_path: &Path) -> Result<Vec<String>, String> {
        Err(NO.into())
    }
}
