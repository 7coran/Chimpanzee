// Reel Studio's window. It opens at once with a "Starting…" screen (--splash) and moves to Reel Studio's local page
// (--url) as soon as the engine (Python) answers. Size, position and maximised state are remembered between runs.
// Anything that goes wrong is written to %LOCALAPPDATA%\Reel Studio\logs\window.log (--log overrides).
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::Write;
use tauri::{WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_window_state::{StateFlags, WindowExt};

fn arg(name: &str) -> Option<String> {
    let args: Vec<String> = std::env::args().collect();
    args.iter().position(|a| a == name).and_then(|i| args.get(i + 1)).cloned()
}

fn log_path() -> std::path::PathBuf {
    if let Some(p) = arg("--log") {
        return p.into();
    }
    let base = std::env::var("LOCALAPPDATA").map(std::path::PathBuf::from).unwrap_or_else(|_| std::env::temp_dir());
    base.join("Reel Studio").join("logs").join("window.log")
}

fn max_flag() -> std::path::PathBuf {
    log_path().parent().and_then(|p| p.parent()).map(|p| p.join("window-maximized")).unwrap_or_else(|| "window-maximized".into())
}

fn log(msg: &str) {
    let p = log_path();
    let _ = std::fs::create_dir_all(p.parent().unwrap_or(std::path::Path::new(".")));
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(&p) {
        let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
        let _ = writeln!(f, "[{}] {}", t, msg);
    }
}

fn main() {
    std::panic::set_hook(Box::new(|info| log(&format!("crashed: {}", info))));
    let url = arg("--url").unwrap_or_else(|| "http://127.0.0.1:1/".to_string());
    let theme = arg("--theme").unwrap_or_default();
    let splash = std::env::args().any(|a| a == "--splash");
    let maximized = std::env::args().any(|a| a == "--maximized") || max_flag().exists();
    let remember = !std::env::args().any(|a| a == "--no-remember");
    let mut b = tauri::Builder::default();
    if remember {
        b = b.plugin(tauri_plugin_window_state::Builder::default().with_state_flags(StateFlags::all() & !StateFlags::VISIBLE).build());
    }
    let r = b
        .setup(move |app| {
            let init = format!("window.__RS_TARGET = {:?}; window.__RS_THEME = {:?};", url, theme);
            // the last window's WebView2 can take a few seconds to let go of its folder: keep trying for ~15 s
            let make = |target: WebviewUrl| {
                let mut tries = 0;
                loop {
                    let r = WebviewWindowBuilder::new(app, "main", target.clone())
                        .title("Reel Studio")
                        .inner_size(1400.0, 880.0)
                        .min_inner_size(980.0, 620.0)
                        .initialization_script(&init)
                        .visible(false)
                        .build();
                    match r {
                        Ok(w) => break Ok(w),
                        Err(e) if tries < 30 && format!("{e}").contains("in use") => {
                            if tries == 0 {
                                log("the last window is still closing; waiting for it");
                            }
                            tries += 1;
                            std::thread::sleep(std::time::Duration::from_millis(500));
                        }
                        Err(e) => break Err(e),
                    }
                }
            };
            let external = || WebviewUrl::External(url.parse().unwrap_or_else(|_| "http://127.0.0.1:1/".parse().unwrap()));
            let w = if splash {
                match make(WebviewUrl::App("index.html".into())) {
                    Ok(w) => w,
                    Err(e) => {
                        log(&format!("starting screen failed ({e}); opening the page directly"));
                        make(external())?
                    }
                }
            } else {
                make(external())?
            };
            if remember {
                if let Err(e) = w.restore_state(StateFlags::all() & !StateFlags::VISIBLE) {
                    log(&format!("couldn't restore the window's size: {e}"));
                }
            }
            if maximized && !w.is_maximized().unwrap_or(false) {
                let _ = w.maximize();
            }
            let _ = w.show();
            if maximized {
                let _ = w.maximize();       // again: a hidden window doesn't always keep it on Windows
            }
            let _ = w.set_focus();
            let w2 = w.clone();
            w.on_window_event(move |e| {
                if let tauri::WindowEvent::CloseRequested { .. } = e {
                    if w2.is_maximized().unwrap_or(false) {
                        let _ = std::fs::write(max_flag(), b"1");
                    } else {
                        let _ = std::fs::remove_file(max_flag());
                    }
                }
            });
            Ok(())
        })
        .run(tauri::generate_context!());
    if let Err(e) = r {
        log(&format!("window couldn't start: {e}"));
        std::process::exit(3);
    }
}
