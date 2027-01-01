//! The Windows side of screen.rs: Windows Graphics Capture (Windows 10 1903+), Media Foundation (MP4), Windows.Media.Ocr.
//! All of it is part of Windows; the user installs nothing and is not asked for a permission.
use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use std::collections::VecDeque;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::channel;
use std::sync::{Arc, Mutex};
use std::thread::{JoinHandle, sleep};
use std::time::{Duration, Instant};
use windows::Foundation::{IClosable, TypedEventHandler};
use windows::Globalization::Language;
use windows::Graphics::Capture::{Direct3D11CaptureFramePool, GraphicsCaptureItem, GraphicsCaptureSession};
use windows::Graphics::DirectX::{Direct3D11::IDirect3DDevice, DirectXPixelFormat};
use windows::Graphics::Imaging::{
    BitmapAlphaMode, BitmapDecoder, BitmapInterpolationMode, BitmapPixelFormat, BitmapTransform, ColorManagementMode, ExifOrientationMode,
};
use windows::Graphics::SizeInt32;
use windows::Media::Ocr::OcrEngine;
use windows::Storage::{FileAccessMode, StorageFile};
use windows::Win32::Foundation::{HMODULE, HWND, LPARAM, POINT};
use windows::Win32::Graphics::Direct3D::{D3D_DRIVER_TYPE_HARDWARE, D3D_DRIVER_TYPE_WARP};
use windows::Win32::Graphics::Direct3D11::*;
use windows::Win32::Graphics::Dxgi::IDXGIDevice;
use windows::Win32::Graphics::Gdi::{MONITOR_DEFAULTTOPRIMARY, MonitorFromPoint};
use windows::Win32::Media::MediaFoundation::*;
use windows::Win32::System::Com::{COINIT_MULTITHREADED, CoInitializeEx};
use windows::Win32::System::WinRT::Direct3D11::{CreateDirect3D11DeviceFromDXGIDevice, IDirect3DDxgiInterfaceAccess};
use windows::Win32::System::WinRT::Graphics::Capture::IGraphicsCaptureItemInterop;
use windows::Win32::UI::WindowsAndMessaging::{
    EnumWindows, GetWindowThreadProcessId, IsWindowVisible, SetWindowDisplayAffinity, WDA_EXCLUDEFROMCAPTURE, WDA_NONE,
};
use windows::core::{BOOL, HSTRING, Interface};

type Res<T> = windows::core::Result<T>;
const FPS: u64 = 30;
const RATE: usize = 48000;
const SECOND: i64 = 10_000_000; // Media Foundation counts in 100 ns

fn text(e: windows::core::Error) -> String {
    format!("{} (0x{:08X})", e.message(), e.code().0)
}

fn use_com() {
    // SAFETY: once per thread; "already initialized" is fine
    let _ = unsafe { CoInitializeEx(None, COINIT_MULTITHREADED) };
}

pub fn allowed() -> bool {
    true
}

/// Keeps this app's own windows out of every picture (Windows 10 2004+; older ones show them).
struct HideOwnWindows;

impl HideOwnWindows {
    fn new() -> Self {
        Self::set(true);
        Self
    }
    fn set(hidden: bool) {
        unsafe extern "system" fn each(w: HWND, hidden: LPARAM) -> BOOL {
            let mut pid = 0;
            // SAFETY: `w` comes from EnumWindows, `pid` is a valid place to write to
            unsafe {
                GetWindowThreadProcessId(w, Some(&mut pid));
                if pid == std::process::id() && IsWindowVisible(w).as_bool() {
                    let _ = SetWindowDisplayAffinity(w, if hidden.0 == 1 { WDA_EXCLUDEFROMCAPTURE } else { WDA_NONE });
                }
            }
            true.into()
        }
        // SAFETY: `each` lives as long as the program
        let _ = unsafe { EnumWindows(Some(each), LPARAM(isize::from(hidden))) };
    }
}

impl Drop for HideOwnWindows {
    fn drop(&mut self) {
        Self::set(false);
    }
}

/// The main screen in real pixels.
struct Capture {
    device: ID3D11Device,
    ctx: ID3D11DeviceContext,
    d3d: IDirect3DDevice,
    pool: Direct3D11CaptureFramePool,
    session: GraphicsCaptureSession,
    item: GraphicsCaptureItem,
    size: SizeInt32,
}

impl Capture {
    fn new(cursor: bool) -> Res<Self> {
        // SAFETY: Direct3D / WinRT interop; every result is checked
        unsafe {
            let (mut device, mut ctx) = (None, None);
            // WARP: a PC or a virtual machine without a graphics card
            for kind in [D3D_DRIVER_TYPE_HARDWARE, D3D_DRIVER_TYPE_WARP] {
                let flags = D3D11_CREATE_DEVICE_BGRA_SUPPORT;
                let r = D3D11CreateDevice(None, kind, HMODULE::default(), flags, None, D3D11_SDK_VERSION, Some(&mut device), None, Some(&mut ctx));
                if r.is_ok() {
                    break;
                }
            }
            let none = || windows::core::Error::from(windows::Win32::Foundation::E_FAIL);
            let (device, ctx) = (device.ok_or_else(none)?, ctx.ok_or_else(none)?);
            let d3d: IDirect3DDevice = CreateDirect3D11DeviceFromDXGIDevice(&device.cast::<IDXGIDevice>()?)?.cast()?;
            let screen = MonitorFromPoint(POINT::default(), MONITOR_DEFAULTTOPRIMARY);
            let item: GraphicsCaptureItem = windows::core::factory::<GraphicsCaptureItem, IGraphicsCaptureItemInterop>()?.CreateForMonitor(screen)?;
            let size = item.Size()?;
            let pool = Direct3D11CaptureFramePool::CreateFreeThreaded(&d3d, DirectXPixelFormat::B8G8R8A8UIntNormalized, 2, size)?;
            let session = pool.CreateCaptureSession(&item)?;
            let _ = session.SetIsCursorCaptureEnabled(cursor);
            let _ = session.SetIsBorderRequired(false); // the yellow frame: only Windows 11 can leave it out
            session.StartCapture()?;
            Ok(Self { device, ctx, d3d, pool, session, item, size })
        }
    }

    /// The newest picture as BGRA rows from top to bottom. `None`: nothing on the screen has changed.
    fn newest(&mut self) -> Res<Option<(usize, usize, Vec<u8>)>> {
        let mut last = None;
        while let Ok(f) = self.pool.TryGetNextFrame() {
            if let Some(old) = last.replace(f) {
                old.cast::<IClosable>()?.Close()?;
            }
        }
        let Some(frame) = last else { return Ok(None) };
        let size = frame.ContentSize()?;
        if size != self.size {
            // The user changed the resolution.
            self.size = size;
            self.pool.Recreate(&self.d3d, DirectXPixelFormat::B8G8R8A8UIntNormalized, 2, size)?;
            return Ok(None);
        }
        // SAFETY: the texture is copied to one that the processor can read; Map is followed by Unmap
        unsafe {
            let tex: ID3D11Texture2D = frame.Surface()?.cast::<IDirect3DDxgiInterfaceAccess>()?.GetInterface()?;
            let mut d = D3D11_TEXTURE2D_DESC::default();
            tex.GetDesc(&mut d);
            (d.Usage, d.BindFlags, d.CPUAccessFlags, d.MiscFlags) = (D3D11_USAGE_STAGING, 0, D3D11_CPU_ACCESS_READ.0 as u32, 0);
            let mut copy = None;
            self.device.CreateTexture2D(&d, None, Some(&mut copy))?;
            let Some(copy) = copy else { return Ok(None) };
            self.ctx.CopyResource(&copy, &tex);
            let mut m = D3D11_MAPPED_SUBRESOURCE::default();
            self.ctx.Map(&copy, 0, D3D11_MAP_READ, 0, Some(&mut m))?;
            let (w, h, pitch) = ((size.Width as usize).min(d.Width as usize), (size.Height as usize).min(d.Height as usize), m.RowPitch as usize);
            let rows = std::slice::from_raw_parts(m.pData.cast::<u8>(), pitch * (h - 1) + w * 4);
            let mut px = Vec::with_capacity(w * h * 4);
            rows.chunks(pitch).for_each(|r| px.extend_from_slice(&r[..w * 4]));
            self.ctx.Unmap(&copy, 0);
            frame.cast::<IClosable>()?.Close()?;
            Ok(Some((w, h, px)))
        }
    }

    fn first(&mut self) -> Result<(usize, usize, Vec<u8>), String> {
        let t = Instant::now();
        while t.elapsed() < Duration::from_secs(5) {
            if let Some(f) = self.newest().map_err(text)? {
                return Ok(f);
            }
            sleep(Duration::from_millis(5));
        }
        Err("没有取到屏幕画面".into())
    }
}

impl Drop for Capture {
    fn drop(&mut self) {
        let _ = self.session.Close();
        let _ = self.pool.Close();
    }
}

pub fn screenshot(path: &Path) -> Result<(), String> {
    use_com();
    let _hidden = HideOwnWindows::new();
    sleep(Duration::from_millis(60)); // until Windows has drawn the screen without them
    let (w, h, mut px) = Capture::new(false).map_err(text)?.first()?;
    for p in px.as_chunks_mut::<4>().0 {
        p.swap(0, 2);
        p[3] = 255;
    }
    let file = std::fs::File::create(path).map_err(|e| e.to_string())?;
    let mut png = png::Encoder::new(std::io::BufWriter::new(file), w as u32, h as u32);
    png.set_color(png::ColorType::Rgba);
    png.set_depth(png::BitDepth::Eight);
    png.write_header().and_then(|mut o| o.write_image_data(&px)).map_err(|e| e.to_string())
}

/// What one sound device played or heard, as 48 kHz stereo; `start` is the position of its first sample in the recording.
#[derive(Default)]
struct Track {
    start: usize,
    samples: VecDeque<[f32; 2]>,
}

/// `output`: what the computer plays (an input stream on the output device), else the microphone.
fn listen(output: bool, zero: Instant) -> Result<(cpal::Stream, Arc<Mutex<Track>>), String> {
    let host = cpal::default_host();
    let (dev, cfg) = if output {
        let d = host.default_output_device().ok_or("没有找到播放声音的设备")?;
        let c = d.default_output_config();
        (d, c)
    } else {
        let d = host.default_input_device().ok_or("没有找到麦克风")?;
        let c = d.default_input_config();
        (d, c)
    };
    let cfg = cfg.map_err(|e| e.to_string())?;
    if cfg.sample_format() != cpal::SampleFormat::F32 {
        return Err(format!("不支持的声音格式 {}", cfg.sample_format()));
    }
    let c = cfg.config();
    let (ch, step) = (c.channels as usize, c.sample_rate as f64 / RATE as f64);
    let track = Arc::new(Mutex::new(Track::default()));
    let (t, mut at) = (track.clone(), 0.0f64);
    let hear = move |d: &[f32], _: &cpal::InputCallbackInfo| {
        let n = d.len() / ch;
        let now = (zero.elapsed().as_secs_f64() * RATE as f64) as usize;
        let Ok(mut t) = t.lock() else { return };
        let end = t.start + t.samples.len();
        // Windows sends nothing at all while nothing plays: fill the gap, or the sound runs ahead of the picture.
        let begin = now.saturating_sub((n as f64 / step) as usize);
        if begin > end + RATE / 20 {
            t.samples.extend(std::iter::repeat_n([0.0; 2], begin - end));
        } else if end > now + RATE / 10 {
            return; // the device's clock is a little fast
        }
        while (at as usize) < n {
            let i = at as usize * ch;
            t.samples.push_back([d[i], d[i + usize::from(ch > 1)]]);
            at += step;
        }
        at -= n as f64;
    };
    let stream = dev.build_input_stream(c, hear, |e| eprintln!("sound: {e}"), None).map_err(|e| e.to_string())?;
    stream.play().map_err(|e| e.to_string())?;
    Ok((stream, track))
}

/// An MP4 with H.264 and AAC, written by Windows itself.
struct Mp4 {
    writer: IMFSinkWriter,
    video: u32,
    audio: Option<u32>,
}

impl Mp4 {
    fn new(path: &Path, w: usize, h: usize, sound: bool) -> Res<Self> {
        let pair = |a: usize, b: usize| ((a as u64) << 32) | b as u64;
        // SAFETY: Media Foundation set-up as documented; every result is checked
        unsafe {
            MFStartup(MF_VERSION, MFSTARTUP_FULL)?;
            let writer = MFCreateSinkWriterFromURL(&HSTRING::from(path), None, None)?;
            let video_type = |format: &windows::core::GUID| -> Res<IMFMediaType> {
                let t = MFCreateMediaType()?;
                t.SetGUID(&MF_MT_MAJOR_TYPE, &MFMediaType_Video)?;
                t.SetGUID(&MF_MT_SUBTYPE, format)?;
                t.SetUINT32(&MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive.0 as u32)?;
                t.SetUINT64(&MF_MT_FRAME_SIZE, pair(w, h))?;
                t.SetUINT64(&MF_MT_FRAME_RATE, pair(FPS as usize, 1))?;
                t.SetUINT64(&MF_MT_PIXEL_ASPECT_RATIO, pair(1, 1))?;
                Ok(t)
            };
            let out = video_type(&MFVideoFormat_H264)?;
            out.SetUINT32(&MF_MT_AVG_BITRATE, (w * h * 4).clamp(4_000_000, 30_000_000) as u32)?;
            let video = writer.AddStream(&out)?;
            let input = video_type(&MFVideoFormat_RGB32)?;
            input.SetUINT32(&MF_MT_DEFAULT_STRIDE, (w * 4) as u32)?; // positive: top to bottom, else the video is upside down
            writer.SetInputMediaType(video, &input, None)?;
            let mut audio = None;
            if sound {
                let sound_type = |format: &windows::core::GUID| -> Res<IMFMediaType> {
                    let t = MFCreateMediaType()?;
                    t.SetGUID(&MF_MT_MAJOR_TYPE, &MFMediaType_Audio)?;
                    t.SetGUID(&MF_MT_SUBTYPE, format)?;
                    t.SetUINT32(&MF_MT_AUDIO_NUM_CHANNELS, 2)?;
                    t.SetUINT32(&MF_MT_AUDIO_SAMPLES_PER_SECOND, RATE as u32)?;
                    t.SetUINT32(&MF_MT_AUDIO_BITS_PER_SAMPLE, 16)?;
                    Ok(t)
                };
                let out = sound_type(&MFAudioFormat_AAC)?;
                out.SetUINT32(&MF_MT_AUDIO_AVG_BYTES_PER_SECOND, 24000)?;
                let input = sound_type(&MFAudioFormat_PCM)?;
                input.SetUINT32(&MF_MT_AUDIO_BLOCK_ALIGNMENT, 4)?;
                input.SetUINT32(&MF_MT_AUDIO_AVG_BYTES_PER_SECOND, RATE as u32 * 4)?;
                let i = writer.AddStream(&out)?;
                writer.SetInputMediaType(i, &input, None)?;
                audio = Some(i);
            }
            writer.BeginWriting()?;
            Ok(Self { writer, video, audio })
        }
    }

    fn write(&self, stream: u32, data: &[u8], time: i64, duration: i64) -> Res<()> {
        // SAFETY: the buffer is as long as `data`; Lock is followed by Unlock
        unsafe {
            let b = MFCreateMemoryBuffer(data.len() as u32)?;
            let mut p = std::ptr::null_mut();
            b.Lock(&mut p, None, None)?;
            std::ptr::copy_nonoverlapping(data.as_ptr(), p, data.len());
            b.Unlock()?;
            b.SetCurrentLength(data.len() as u32)?;
            let s = MFCreateSample()?;
            s.AddBuffer(&b)?;
            s.SetSampleTime(time)?;
            s.SetSampleDuration(duration)?;
            self.writer.WriteSample(stream, &s)
        }
    }

    /// The mix of all tracks from sample `from` to `to`.
    fn sound(&self, tracks: &[Arc<Mutex<Track>>], from: usize, to: usize) -> Res<()> {
        let Some(stream) = self.audio.filter(|_| to > from) else { return Ok(()) };
        let mut mix = vec![[0.0f32; 2]; to - from];
        for t in tracks {
            let Ok(mut t) = t.lock() else { continue };
            for (i, m) in (from..to).zip(&mut mix) {
                if i >= t.start
                    && let Some(s) = t.samples.pop_front()
                {
                    t.start += 1;
                    m[0] += s[0];
                    m[1] += s[1];
                }
            }
            if t.samples.is_empty() {
                t.start = t.start.max(to);
            }
        }
        let pcm: Vec<u8> = mix.iter().flatten().flat_map(|v| ((v.clamp(-1.0, 1.0) * 32767.0) as i16).to_le_bytes()).collect();
        let at = |n: usize| n as i64 * SECOND / RATE as i64;
        self.write(stream, &pcm, at(from), at(to) - at(from))
    }
}

/// Fits a picture into the video: half size above 4096 × 2304 (the limit of H.264 in Windows), cut or black at the edges.
fn fit(src: &(usize, usize, Vec<u8>), half: usize, w: usize, h: usize, out: &mut [u8]) {
    let (sw, sh, px) = src;
    out.fill(0);
    for y in 0..h.min(sh / half) {
        for x in 0..w.min(sw / half) {
            let (i, o) = ((y * sw + x) * half * 4, (y * w + x) * 4);
            if half == 1 {
                out[o..o + 4].copy_from_slice(&px[i..i + 4]);
            } else {
                for c in 0..4 {
                    let s = |k: usize| u32::from(px[k + c]);
                    out[o + c] = ((s(i) + s(i + 4) + s(i + sw * 4) + s(i + sw * 4 + 4)) / 4) as u8;
                }
            }
        }
    }
}

pub struct Recording {
    stop: Arc<AtomicBool>,
    thread: JoinHandle<Result<(), String>>,
    path: PathBuf,
}

fn record(path: &Path, sound: bool, mic: bool, stop: &AtomicBool, ready: &dyn Fn()) -> Result<(), String> {
    use_com();
    let _hidden = HideOwnWindows::new();
    let mut screen = Capture::new(true).map_err(text)?;
    let gone = Arc::new(AtomicBool::new(false));
    let g = gone.clone();
    let unplugged = TypedEventHandler::new(move |_, _| {
        g.store(true, Ordering::Relaxed);
        Ok(())
    });
    screen.item.Closed(&unplugged).map_err(text)?;
    let mut picture = screen.first()?;
    let half = if picture.0 > 4096 || picture.1 > 2304 { 2 } else { 1 };
    let (w, h) = (picture.0 / half / 2 * 2, picture.1 / half / 2 * 2);
    let mp4 = Mp4::new(path, w, h, sound || mic).map_err(text)?;
    let zero = Instant::now();
    let mut sources = Vec::new();
    for (on, output) in [(sound, true), (mic, false)] {
        if on {
            sources.push(listen(output, zero)?);
        }
    }
    let tracks: Vec<_> = sources.iter().map(|s| s.1.clone()).collect();
    ready();
    let mut frame = vec![0; w * h * 4];
    fit(&picture, half, w, h, &mut frame);
    let (mut n, mut heard) = (0u64, 0);
    let at = |n: u64| (n as i64) * SECOND / FPS as i64;
    // A picture 30 times a second also when the screen stands still, else the video is shorter than the recording.
    while !stop.load(Ordering::Relaxed) && !gone.load(Ordering::Relaxed) {
        if let Some(p) = screen.newest().map_err(text)? {
            picture = p;
            fit(&picture, half, w, h, &mut frame);
        }
        // A slow PC leaves pictures out and keeps the time.
        let next = (n + 1).max((zero.elapsed().as_secs_f64() * FPS as f64) as u64);
        mp4.write(mp4.video, &frame, at(n), at(next) - at(n)).map_err(text)?;
        n = next;
        // A fifth of a second behind, so that the sound of this moment has arrived.
        let to = (zero.elapsed().as_secs_f64() * RATE as f64) as usize;
        let to = to.saturating_sub(RATE / 5);
        mp4.sound(&tracks, heard, to.max(heard)).map_err(text)?;
        heard = heard.max(to);
        sleep((Duration::from_secs_f64(n as f64 / FPS as f64)).saturating_sub(zero.elapsed()));
    }
    sleep(Duration::from_millis(200));
    drop(screen);
    mp4.sound(&tracks, heard, (n as usize * RATE / FPS as usize).max(heard)).map_err(text)?;
    // SAFETY: the last call on this writer
    unsafe { mp4.writer.Finalize() }.map_err(text)
}

pub fn start(path: PathBuf, sound: bool, mic: bool, on_end: impl Fn(Option<String>) + Send + Sync + 'static) -> Result<Recording, String> {
    let (stop, (tx, ready)) = (Arc::new(AtomicBool::new(false)), channel());
    let (s, p) = (stop.clone(), path.clone());
    let thread = std::thread::spawn(move || {
        let started = AtomicBool::new(false);
        let r = record(&p, sound, mic, &s, &|| {
            started.store(true, Ordering::Relaxed);
            let _ = tx.send(Ok(()));
        });
        if started.load(Ordering::Relaxed) {
            on_end(r.clone().err());
        } else {
            let _ = tx.send(r.clone());
        }
        r
    });
    ready.recv().map_err(|e| e.to_string())??;
    Ok(Recording { stop, thread, path })
}

impl Recording {
    pub fn stop(self) -> Result<PathBuf, String> {
        self.stop.store(true, Ordering::Relaxed);
        match self.thread.join() {
            Ok(Ok(())) => Ok(self.path),
            Ok(Err(e)) => Err(format!("录屏没有保存成功：{e}")),
            Err(_) => Err("录屏没有保存成功".into()),
        }
    }
}

/// Chinese when Windows has it (it reads English too), else the user's own languages.
fn reader() -> Res<OcrEngine> {
    for l in OcrEngine::AvailableRecognizerLanguages()? {
        if l.LanguageTag()?.to_string().starts_with("zh") {
            return OcrEngine::TryCreateFromLanguage(&Language::CreateLanguage(&l.LanguageTag()?)?);
        }
    }
    OcrEngine::TryCreateFromUserProfileLanguages()
}

pub fn read_text(path: &Path) -> Result<Vec<String>, String> {
    use_com();
    if !path.is_file() {
        return Err("找不到这张图片".into());
    }
    let engine = reader().map_err(|_| "这台电脑还没有文字识别语言包：请在 设置 → 时间和语言 → 语言和区域 里添加中文")?;
    let read = || -> Res<Vec<String>> {
        let file = StorageFile::GetFileFromPathAsync(&HSTRING::from(path))?.join()?;
        let image = BitmapDecoder::CreateAsync(&file.OpenAsync(FileAccessMode::Read)?.join()?)?.join()?;
        // A picture above the limit is refused.
        let (w, h, max) = (image.PixelWidth()?, image.PixelHeight()?, OcrEngine::MaxImageDimension()?);
        let k = (f64::from(max) / f64::from(w.max(h))).min(1.0);
        let size = BitmapTransform::new()?;
        size.SetScaledWidth((f64::from(w) * k) as u32)?;
        size.SetScaledHeight((f64::from(h) * k) as u32)?;
        size.SetInterpolationMode(BitmapInterpolationMode::Fant)?;
        let bitmap = image
            .GetSoftwareBitmapTransformedAsync(
                BitmapPixelFormat::Bgra8,
                BitmapAlphaMode::Premultiplied,
                &size,
                ExifOrientationMode::IgnoreExifOrientation,
                ColorManagementMode::DoNotColorManage,
            )?
            .join()?;
        let mut lines = Vec::new();
        for line in engine.RecognizeAsync(&bitmap)?.join()?.Lines()? {
            // Each Chinese character is a "word": a space belongs only between words in Latin letters or numbers.
            let mut s = String::new();
            for word in line.Words()? {
                let word = word.Text()?.to_string();
                if s.chars().last().is_some_and(|c| c.is_ascii()) && word.chars().next().is_some_and(|c| c.is_ascii()) {
                    s.push(' ');
                }
                s.push_str(&word);
            }
            lines.push(s);
        }
        Ok(lines)
    };
    read().map_err(text)
}
