//! The shared context every thread holds (an `Arc<Ctx>`): settings, state, the background
//! readers' data, and the queues the web server uses to ask the clock link to do things.
//!
//! Grew out of the module-level globals of legacy/python-app/app.py (cfg, state, clock_requests,
//! uploads, grid_preview, sync_now, stop).
use crate::{audio::AudioShared, config::Settings, metrics::Metrics, release::Release, state::State};
use serde_json::{Map, Value};
use std::collections::VecDeque;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::{Duration, Instant};

/// Sleep up to `d`, waking within 100 ms when `stop` is set (the app is quitting).
pub fn sleep_unless_stopped(stop: &AtomicBool, d: Duration) {
    const POLL: Duration = Duration::from_millis(100);
    let end = Instant::now() + d;
    while !stop.load(Ordering::Relaxed) {
        let left = end.saturating_duration_since(Instant::now());
        if left.is_zero() {
            break;
        }
        std::thread::sleep(left.min(POLL));
    }
}

/// A flash upload for the clock (app.py `uploads` jobs).
#[derive(Clone, Debug, PartialEq)]
pub enum UploadJob {
    /// a built-in animation, run by the clock itself (GANIM / /api/set)
    Anim { name: String, fps: u32, frame: bool },
    /// drawn frames (GCLR/GADD/GCOMMIT / POST /api/frames), at most 80
    Frames { frames: Vec<[u8; 7]>, fps: u32, frame: bool },
}

/// Result of changing clock-owned settings: Ok(warning map, if any) or Err(per-key errors).
pub type ClockReply = Result<Option<Value>, Value>;

/// One CFGSET / POST /api/set for the link thread; it answers on `reply`. With `web_password`
/// set it's a WEBPASS instead (USB only; `patch` is empty).
pub struct ClockRequest {
    pub patch: Map<String, Value>,
    pub web_password: Option<String>,
    pub reply: mpsc::Sender<ClockReply>,
}

/// The drawing tool's live preview (app.py grid_preview): shown for 2 s after `at`.
#[derive(Clone, Debug)]
pub struct GridPreview {
    pub rows: [u8; 7],
    pub frame: bool,
    pub at: Option<Instant>,
}

pub struct Ctx {
    pub cfg_path: PathBuf,
    /// the app's own settings (saved in `cfg_path`)
    pub settings: Mutex<Settings>,
    pub state: Mutex<State>,
    pub audio: Arc<Mutex<AudioShared>>,
    pub metrics: Arc<Mutex<Metrics>>,
    pub clock_requests: Mutex<Vec<ClockRequest>>,
    pub uploads: Mutex<VecDeque<UploadJob>>,
    pub grid_preview: Mutex<GridPreview>,
    pub sync_now: AtomicBool,
    pub stop: Arc<AtomicBool>,
    /// the firmware this app ships (built into the exe) and its version
    pub release: Option<Release>,
    pub firmware: &'static [u8],
    /// optional WFD2 (ESP32-S3) firmware shipped alongside WFD1
    pub release_wfd2: Option<Release>,
    pub firmware_wfd2: &'static [u8],
}

impl Ctx {
    pub fn new(cfg_path: PathBuf, release: Option<Release>, firmware: &'static [u8]) -> Self {
        let settings = crate::config::load(&cfg_path);
        let state = State { release: release.clone(), ..State::default() };
        Ctx {
            cfg_path,
            settings: Mutex::new(settings),
            state: Mutex::new(state),
            audio: Arc::default(),
            metrics: Arc::default(),
            clock_requests: Mutex::default(),
            uploads: Mutex::default(),
            grid_preview: Mutex::new(GridPreview { rows: [0; 7], frame: false, at: None }),
            sync_now: AtomicBool::new(false),
            stop: Arc::new(AtomicBool::new(false)),
            release,
            firmware,
            release_wfd2: None,
            firmware_wfd2: &[],
        }
    }

    /// Attach a WFD2 (ESP32-S3) firmware image to be used when a WFD2 clock is connected.
    pub fn with_wfd2(mut self, release: Option<Release>, firmware: &'static [u8]) -> Self {
        self.release_wfd2 = release;
        self.firmware_wfd2 = firmware;
        self
    }

    /// The shipped release and OTA binary matching `target` ("wfd2" -> ESP32-S3, else WFD1 ESP32).
    pub fn release_for(&self, target: Option<&str>) -> (Option<&Release>, &'static [u8]) {
        if target == Some("wfd2") {
            (self.release_wfd2.as_ref(), self.firmware_wfd2)
        } else {
            (self.release.as_ref(), self.firmware)
        }
    }

    /// A snapshot of the app settings.
    pub fn settings(&self) -> Settings {
        self.settings_mut().clone()
    }

    /// The app settings, locked (to read a field or two, or to change them).
    pub fn settings_mut(&self) -> MutexGuard<'_, Settings> {
        self.settings.lock().unwrap_or_else(|e| e.into_inner())
    }

    pub fn state(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(|e| e.into_inner())
    }

    pub fn stopping(&self) -> bool {
        self.stop.load(Ordering::Relaxed)
    }

    /// Change clock-owned settings through the link thread and wait for its answer
    /// (app.py set_clock). Errors are per-key maps, like the clock's own.
    pub fn set_clock(&self, patch: Map<String, Value>, timeout: Duration) -> ClockReply {
        let per_key = |msg: &str| {
            Value::Object(patch.keys().map(|k| (k.clone(), Value::String(msg.into()))).collect())
        };
        if !self.state().connected {
            return Err(per_key("clock not connected"));
        }
        let (tx, rx) = mpsc::channel();
        let keys = per_key("clock didn't answer");
        self.clock_requests.lock().unwrap_or_else(|e| e.into_inner()).push(ClockRequest { patch, web_password: None, reply: tx });
        rx.recv_timeout(timeout).unwrap_or(Err(keys))
    }

    /// Set ("" = remove) the clock's web password over USB; errors are {"password": reason}.
    /// The link thread also saves it as the app's `clock_pass` so WiFi and updates keep working.
    pub fn set_web_password(&self, password: &str, timeout: Duration) -> ClockReply {
        let err = |m: &str| Err(serde_json::json!({ "password": m }));
        let st = self.state();
        if !st.connected {
            return err("clock not connected");
        }
        if st.link.as_deref() != Some("usb") {
            return err("connect the clock by USB to change its password");
        }
        drop(st);
        let (tx, rx) = mpsc::channel();
        self.clock_requests.lock().unwrap_or_else(|e| e.into_inner()).push(ClockRequest {
            patch: Map::new(),
            web_password: Some(password.to_string()),
            reply: tx,
        });
        rx.recv_timeout(timeout).unwrap_or_else(|_| err("clock didn't answer"))
    }

    /// The setting the clock reports for `key` (state.clock), else `default`.
    pub fn clock_setting(&self, key: &str, default: Value) -> Value {
        self.state().clock.as_ref().and_then(|c| c.get(key).cloned()).unwrap_or(default)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sleep_unless_stopped_waits_or_returns_at_once() {
        let stop = AtomicBool::new(false);
        let t = Instant::now();
        sleep_unless_stopped(&stop, Duration::from_millis(150));
        assert!(t.elapsed() >= Duration::from_millis(150));
        stop.store(true, Ordering::Relaxed);
        let t = Instant::now();
        sleep_unless_stopped(&stop, Duration::from_secs(10));
        assert!(t.elapsed() < Duration::from_secs(1), "the app is stopping: no wait");
    }
}
