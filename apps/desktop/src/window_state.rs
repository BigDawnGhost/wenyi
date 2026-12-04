//! Restores and persists the main window's normal bounds.

use std::{
    path::{Path, PathBuf},
    sync::{mpsc, Arc, Mutex},
    thread,
    time::Duration,
};

use serde::{Deserialize, Serialize};
use tauri::{PhysicalPosition, PhysicalSize, WebviewWindow, WindowEvent};

use crate::{mutex::lock, native_preferences};

const FILE: &str = "window-state.json";
const VERSION: u8 = 1;
const SAVE_DELAY: Duration = Duration::from_millis(500);
pub(crate) const MIN_WIDTH: f64 = 1024.0;
pub(crate) const MIN_HEIGHT: f64 = 600.0;
pub(crate) const DEFAULT_WIDTH: f64 = 1280.0;
pub(crate) const DEFAULT_HEIGHT: f64 = 850.0;

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Document {
    version: u8,
    width: f64,
    height: f64,
    #[serde(default)]
    x: Option<i32>,
    #[serde(default)]
    y: Option<i32>,
    scale: f64,
    maximized: bool,
    #[serde(default)]
    fullscreen: bool,
}

#[derive(Clone, Copy, Debug, PartialEq)]
struct Bounds {
    width: f64,
    height: f64,
    x: Option<i32>,
    y: Option<i32>,
    scale: f64,
    maximized: bool,
    fullscreen: bool,
}

#[derive(Clone, Copy, Debug)]
struct WorkArea {
    x: i32,
    y: i32,
    width: u32,
    height: u32,
    scale: f64,
}

impl WorkArea {
    fn contains(self, x: f64, y: f64) -> bool {
        let left = f64::from(self.x);
        let top = f64::from(self.y);
        x >= left
            && x < left + f64::from(self.width)
            && y >= top
            && y < top + f64::from(self.height)
    }

    fn distance_sq(self, x: f64, y: f64) -> f64 {
        let left = f64::from(self.x);
        let right = left + f64::from(self.width);
        let top = f64::from(self.y);
        let bottom = top + f64::from(self.height);
        let dx = if x < left {
            left - x
        } else if x > right {
            x - right
        } else {
            0.0
        };
        let dy = if y < top {
            top - y
        } else if y > bottom {
            y - bottom
        } else {
            0.0
        };
        dx * dx + dy * dy
    }
}

#[derive(Clone, Copy, Debug, Default)]
struct Frame {
    width: i32,
    height: i32,
}

#[derive(Clone, Copy, Debug, PartialEq)]
struct Placement {
    width: u32,
    height: u32,
    x: Option<i32>,
    y: Option<i32>,
    logical_width: f64,
    logical_height: f64,
    scale: f64,
    maximized: bool,
    fullscreen: bool,
}

#[derive(Clone, Copy, Debug, Default)]
pub(crate) struct Restore {
    pub(crate) maximized: bool,
    pub(crate) fullscreen: bool,
}

struct Inner {
    root: PathBuf,
    current: Mutex<Bounds>,
    saved: Mutex<Option<Bounds>>,
    window: Mutex<Option<WebviewWindow>>,
}

#[derive(Clone)]
pub(crate) struct WindowState {
    inner: Arc<Inner>,
    dirty: mpsc::SyncSender<()>,
}

impl WindowState {
    pub(crate) fn new(root: &Path) -> Self {
        let inner = Arc::new(Inner {
            root: root.to_path_buf(),
            current: Mutex::new(Bounds {
                width: DEFAULT_WIDTH,
                height: DEFAULT_HEIGHT,
                x: None,
                y: None,
                scale: 1.0,
                maximized: false,
                fullscreen: false,
            }),
            saved: Mutex::new(None),
            window: Mutex::new(None),
        });
        let (dirty, pending) = mpsc::sync_channel(1);
        let writer = Arc::clone(&inner);
        thread::spawn(move || {
            while pending.recv().is_ok() {
                loop {
                    match pending.recv_timeout(SAVE_DELAY) {
                        Ok(()) => continue,
                        Err(mpsc::RecvTimeoutError::Timeout) => break,
                        Err(mpsc::RecvTimeoutError::Disconnected) => return,
                    }
                }
                let window = lock(&writer.window).clone();
                if let Some(window) = window {
                    writer.capture(&window);
                    writer.persist();
                }
            }
        });
        Self { inner, dirty }
    }

    pub(crate) fn restore(&self, window: &WebviewWindow) -> Restore {
        *lock(&self.inner.window) = Some(window.clone());
        if let Some(document) = read_document(&self.inner.root) {
            *lock(&self.inner.saved) = Some(Bounds {
                width: document.width,
                height: document.height,
                x: document.x,
                y: document.y,
                scale: document.scale,
                maximized: document.maximized,
                fullscreen: document.fullscreen,
            });
            let areas = work_areas(window);
            if let Some(placement) = resolve(&document, &areas, frame(window)) {
                let _ = window.set_size(PhysicalSize::new(placement.width, placement.height));
                if let (Some(x), Some(y)) = (placement.x, placement.y) {
                    let _ = window.set_position(PhysicalPosition::new(x, y));
                }
                self.store(
                    Bounds {
                        width: placement.logical_width,
                        height: placement.logical_height,
                        x: placement.x,
                        y: placement.y,
                        scale: placement.scale,
                        maximized: placement.maximized,
                        fullscreen: placement.fullscreen,
                    },
                    false,
                );
                self.mark_dirty();
                if placement.maximized {
                    let _ = window.maximize();
                }
                return Restore {
                    maximized: placement.maximized,
                    fullscreen: placement.fullscreen,
                };
            }
        }
        self.inner.capture(window);
        self.mark_dirty();
        Restore::default()
    }

    pub(crate) fn track(&self, window: &WebviewWindow) {
        *lock(&self.inner.window) = Some(window.clone());
        let state = self.clone();
        window.on_window_event(move |event| {
            if matches!(event, WindowEvent::Resized(_) | WindowEvent::Moved(_)) {
                state.mark_dirty();
            }
        });
    }

    pub(crate) fn flush(&self, window: &WebviewWindow) {
        self.inner.capture(window);
        self.inner.persist();
    }

    fn store(&self, bounds: Bounds, mark: bool) {
        let changed = {
            let mut current = lock(&self.inner.current);
            let changed = *current != bounds;
            *current = bounds;
            changed
        };
        if mark && changed {
            self.mark_dirty();
        }
    }

    fn mark_dirty(&self) {
        let _ = self.dirty.try_send(());
    }
}

impl Inner {
    fn capture(&self, window: &WebviewWindow) {
        if window.is_minimized().unwrap_or(false) {
            return;
        }
        if window.is_fullscreen().unwrap_or(false) {
            let mut current = lock(&self.current);
            current.fullscreen = true;
            return;
        }
        if window.is_maximized().unwrap_or(false) {
            let mut current = lock(&self.current);
            current.maximized = true;
            current.fullscreen = false;
            return;
        }
        self.capture_normal(window);
    }

    fn capture_normal(&self, window: &WebviewWindow) {
        let Ok(scale) = window.scale_factor() else {
            return;
        };
        if !(scale.is_finite() && scale > 0.0) {
            return;
        }
        let Ok(size) = window.inner_size() else {
            return;
        };
        let position = window.outer_position().ok();
        let mut current = lock(&self.current);
        *current = Bounds {
            width: f64::from(size.width) / scale,
            height: f64::from(size.height) / scale,
            x: position.map(|position| position.x),
            y: position.map(|position| position.y),
            scale,
            maximized: false,
            fullscreen: false,
        };
    }

    fn persist(&self) {
        let bounds = *lock(&self.current);
        if *lock(&self.saved) == Some(bounds) {
            return;
        }
        if native_preferences::save(&self.root, FILE, &Document::from(bounds)).is_ok() {
            *lock(&self.saved) = Some(bounds);
        }
    }
}

impl From<Bounds> for Document {
    fn from(bounds: Bounds) -> Self {
        Self {
            version: VERSION,
            width: bounds.width,
            height: bounds.height,
            x: bounds.x,
            y: bounds.y,
            scale: bounds.scale,
            maximized: bounds.maximized,
            fullscreen: bounds.fullscreen,
        }
    }
}

fn read_document(root: &Path) -> Option<Document> {
    native_preferences::read::<Document>(root, FILE)
        .ok()
        .filter(valid)
}

fn valid(document: &Document) -> bool {
    document.version == VERSION
        && document.width.is_finite()
        && document.width > 0.0
        && document.height.is_finite()
        && document.height > 0.0
        && document.scale.is_finite()
        && document.scale > 0.0
}

fn resolve(document: &Document, areas: &[WorkArea], frame: Frame) -> Option<Placement> {
    if !valid(document) {
        return None;
    }
    let areas: Vec<WorkArea> = areas
        .iter()
        .copied()
        .filter(|area| {
            area.scale.is_finite() && area.scale > 0.0 && area.width > 0 && area.height > 0
        })
        .collect();
    if areas.is_empty() {
        return None;
    }
    let center = document.x.zip(document.y).map(|(x, y)| {
        (
            f64::from(x) + document.width * document.scale / 2.0,
            f64::from(y) + document.height * document.scale / 2.0,
        )
    });
    let area = match center {
        Some((center_x, center_y)) => areas
            .iter()
            .copied()
            .find(|area| area.contains(center_x, center_y))
            .or_else(|| {
                areas.iter().copied().min_by(|left, right| {
                    left.distance_sq(center_x, center_y)
                        .total_cmp(&right.distance_sq(center_x, center_y))
                })
            }),
        None => areas
            .iter()
            .copied()
            .find(|area| area.contains(0.0, 0.0))
            .or_else(|| areas.first().copied()),
    }?;
    let frame_width = frame.width.max(0);
    let frame_height = frame.height.max(0);
    let available_width = (f64::from(area.width) - f64::from(frame_width)).max(0.0) / area.scale;
    let available_height = (f64::from(area.height) - f64::from(frame_height)).max(0.0) / area.scale;
    let logical_width = document
        .width
        .clamp(MIN_WIDTH, available_width.max(MIN_WIDTH));
    let logical_height = document
        .height
        .clamp(MIN_HEIGHT, available_height.max(MIN_HEIGHT));
    let width = (logical_width * area.scale)
        .round()
        .clamp(1.0, f64::from(u32::MAX)) as u32;
    let height = (logical_height * area.scale)
        .round()
        .clamp(1.0, f64::from(u32::MAX)) as u32;
    let (x, y) = match (document.x, document.y) {
        (Some(source_x), Some(source_y)) => {
            let outer_width = width as i32 + frame_width;
            let outer_height = height as i32 + frame_height;
            let max_x = area.x + area.width as i32 - outer_width;
            let max_y = area.y + area.height as i32 - outer_height;
            (
                Some(if max_x >= area.x {
                    source_x.clamp(area.x, max_x)
                } else {
                    area.x
                }),
                Some(if max_y >= area.y {
                    source_y.clamp(area.y, max_y)
                } else {
                    area.y
                }),
            )
        }
        _ => (None, None),
    };
    Some(Placement {
        width,
        height,
        x,
        y,
        logical_width,
        logical_height,
        scale: area.scale,
        maximized: document.maximized,
        fullscreen: document.fullscreen,
    })
}

fn work_areas(window: &WebviewWindow) -> Vec<WorkArea> {
    window
        .available_monitors()
        .unwrap_or_default()
        .into_iter()
        .map(|monitor| {
            let work = monitor.work_area();
            WorkArea {
                x: work.position.x,
                y: work.position.y,
                width: work.size.width,
                height: work.size.height,
                scale: monitor.scale_factor(),
            }
        })
        .collect()
}

fn frame(window: &WebviewWindow) -> Frame {
    match (window.outer_size(), window.inner_size()) {
        (Ok(outer), Ok(inner)) => Frame {
            width: outer.width.saturating_sub(inner.width) as i32,
            height: outer.height.saturating_sub(inner.height) as i32,
        },
        _ => Frame::default(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    struct Workspace(PathBuf);

    impl Workspace {
        fn new() -> Self {
            let id = getrandom::u64().unwrap();
            let path = std::env::temp_dir().join(format!("wenyi-window-state-{id:016x}"));
            fs::create_dir(&path).unwrap();
            fs::create_dir(path.join("runtime")).unwrap();
            Self(path)
        }
    }

    impl Drop for Workspace {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    fn area(x: i32, y: i32, width: u32, height: u32, scale: f64) -> WorkArea {
        WorkArea {
            x,
            y,
            width,
            height,
            scale,
        }
    }

    fn document() -> Document {
        Document {
            version: VERSION,
            width: 1200.0,
            height: 800.0,
            x: Some(100),
            y: Some(80),
            scale: 1.0,
            maximized: false,
            fullscreen: false,
        }
    }

    #[test]
    fn restores_saved_geometry_inside_the_work_area() {
        let placement = resolve(
            &document(),
            &[area(0, 0, 1920, 1080, 1.0)],
            Frame {
                width: 16,
                height: 39,
            },
        )
        .unwrap();
        assert_eq!(placement.width, 1200);
        assert_eq!(placement.height, 800);
        assert_eq!((placement.x, placement.y), (Some(100), Some(80)));
        assert_eq!(placement.logical_width, 1200.0);
        assert_eq!(placement.logical_height, 800.0);
        assert!(!placement.maximized);
    }

    #[test]
    fn clamps_size_to_the_minimum_and_the_work_area() {
        let mut small = document();
        small.width = 800.0;
        small.height = 400.0;
        let placement = resolve(&small, &[area(0, 0, 1920, 1080, 1.0)], Frame::default()).unwrap();
        assert_eq!(placement.width, 1024);
        assert_eq!(placement.height, 600);

        let mut large = document();
        large.width = 3000.0;
        large.height = 2000.0;
        let placement = resolve(
            &large,
            &[area(0, 0, 1920, 1080, 1.0)],
            Frame {
                width: 16,
                height: 39,
            },
        )
        .unwrap();
        assert_eq!(placement.width, 1904);
        assert_eq!(placement.height, 1041);
        assert_eq!((placement.x, placement.y), (Some(0), Some(0)));
    }

    #[test]
    fn restores_size_when_the_platform_has_no_window_position() {
        let mut saved = document();
        saved.x = None;
        saved.y = None;
        let placement = resolve(
            &saved,
            &[area(0, 0, 1920, 1080, 1.0)],
            Frame {
                width: 16,
                height: 39,
            },
        )
        .unwrap();
        assert_eq!(placement.width, 1200);
        assert_eq!(placement.height, 800);
        assert_eq!(placement.x, None);
        assert_eq!(placement.y, None);
    }

    #[test]
    fn skips_rewriting_unchanged_bounds() {
        let workspace = Workspace::new();
        let bounds = Bounds {
            width: 1200.0,
            height: 800.0,
            x: Some(100),
            y: Some(80),
            scale: 1.0,
            maximized: false,
            fullscreen: false,
        };
        let inner = Inner {
            root: workspace.0.clone(),
            current: Mutex::new(bounds),
            saved: Mutex::new(Some(bounds)),
            window: Mutex::new(None),
        };
        inner.persist();
        assert!(!workspace.0.join("runtime").join(FILE).exists());

        *lock(&inner.current) = Bounds {
            width: 1100.0,
            ..bounds
        };
        inner.persist();
        assert_eq!(read_document(&workspace.0).unwrap().width, 1100.0);
    }

    #[test]
    fn reopens_on_the_nearest_monitor_when_the_saved_display_is_gone() {
        let mut saved = document();
        saved.x = Some(-5000);
        saved.y = Some(-5000);
        let placement = resolve(
            &saved,
            &[area(0, 0, 1920, 1080, 1.0), area(-1280, 0, 1280, 720, 1.0)],
            Frame {
                width: 16,
                height: 39,
            },
        )
        .unwrap();
        assert_eq!(placement.x, Some(-1280));
        assert_eq!(placement.y, Some(0));
        assert!(placement.x.unwrap() + placement.width as i32 + 16 <= 0);
    }

    #[test]
    fn uses_the_monitor_that_contains_the_saved_center() {
        let mut saved = document();
        saved.x = Some(2050);
        saved.y = Some(100);
        saved.width = 1100.0;
        saved.height = 600.0;
        let placement = resolve(
            &saved,
            &[area(0, 0, 1920, 1080, 1.0), area(1920, 0, 1280, 720, 1.0)],
            Frame {
                width: 16,
                height: 39,
            },
        )
        .unwrap();
        assert_eq!(placement.x, Some(2050));
        assert_eq!(placement.y, Some(81));
    }

    #[test]
    fn ignores_invalid_documents_and_empty_monitor_lists() {
        let mut invalid = document();
        invalid.version = VERSION + 1;
        assert!(resolve(&invalid, &[area(0, 0, 1920, 1080, 1.0)], Frame::default()).is_none());

        let mut invalid = document();
        invalid.width = f64::NAN;
        assert!(resolve(&invalid, &[area(0, 0, 1920, 1080, 1.0)], Frame::default()).is_none());

        assert!(resolve(&document(), &[], Frame::default()).is_none());
    }

    #[test]
    fn round_trips_the_saved_document() {
        let workspace = Workspace::new();
        let mut saved = document();
        saved.fullscreen = true;
        native_preferences::save(&workspace.0, FILE, &saved).unwrap();
        let restored = read_document(&workspace.0).unwrap();
        assert_eq!(restored.version, VERSION);
        assert_eq!(restored.width, 1200.0);
        assert_eq!(restored.height, 800.0);
        assert_eq!((restored.x, restored.y), (Some(100), Some(80)));
        assert_eq!(restored.scale, 1.0);
        assert!(!restored.maximized);
        assert!(restored.fullscreen);
    }

    #[test]
    fn reads_state_written_before_fullscreen_was_tracked() {
        let workspace = Workspace::new();
        fs::write(
            workspace.0.join("runtime").join(FILE),
            br#"{"version":1,"width":1200.0,"height":800.0,"x":100,"y":80,"scale":1.0,"maximized":false}"#,
        )
        .unwrap();
        let restored = read_document(&workspace.0).unwrap();
        assert!(!restored.maximized);
        assert!(!restored.fullscreen);
    }

    #[test]
    fn restores_fullscreen_with_the_pre_fullscreen_normal_bounds() {
        let mut saved = document();
        saved.maximized = true;
        saved.fullscreen = true;
        let placement = resolve(
            &saved,
            &[area(0, 0, 1920, 1080, 1.0)],
            Frame {
                width: 16,
                height: 39,
            },
        )
        .unwrap();
        assert_eq!(placement.width, 1200);
        assert_eq!(placement.height, 800);
        assert!(placement.maximized);
        assert!(placement.fullscreen);
    }
}
