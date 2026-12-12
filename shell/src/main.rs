// Reel Studio's window. It opens at once with a "Starting…" screen (--splash) and moves to Reel Studio's local page
// (--url) as soon as the engine (Python) answers. Size, position and maximised state are remembered between runs.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use tauri::{WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_window_state::{StateFlags, WindowExt};

fn arg(name: &str) -> Option<String> {
    let args: Vec<String> = std::env::args().collect();
    args.iter().position(|a| a == name).and_then(|i| args.get(i + 1)).cloned()
}

fn main() {
    let url = arg("--url").unwrap_or_else(|| "http://127.0.0.1:1/".to_string());
    let theme = arg("--theme").unwrap_or_default();
    let splash = std::env::args().any(|a| a == "--splash");
    let maximized = std::env::args().any(|a| a == "--maximized");
    tauri::Builder::default()
        .plugin(tauri_plugin_window_state::Builder::default().with_state_flags(StateFlags::all()).build())
        .setup(move |app| {
            let target = if splash {
                WebviewUrl::App("index.html".into())
            } else {
                WebviewUrl::External(url.parse().expect("bad --url"))
            };
            let init = format!("window.__RS_TARGET = {:?}; window.__RS_THEME = {:?};", url, theme);
            let w = WebviewWindowBuilder::new(app, "main", target)
                .title("Reel Studio")
                .inner_size(1400.0, 880.0)
                .min_inner_size(980.0, 620.0)
                .initialization_script(&init)
                .visible(false)
                .build()?;
            let _ = w.restore_state(StateFlags::all());
            if maximized && !w.is_maximized().unwrap_or(false) {
                let _ = w.maximize();
            }
            let _ = w.show();
            let _ = w.set_focus();
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("Reel Studio's window couldn't start");
}
