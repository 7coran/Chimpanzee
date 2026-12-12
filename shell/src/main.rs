// Reel Studio's window. Reel Studio's engine (Python) starts this with the address of its local page;
// this just shows that page in a proper native window (WebView2 on Windows) and closes when you close it.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use tauri::{WebviewUrl, WebviewWindowBuilder};

fn arg(name: &str) -> Option<String> {
    let args: Vec<String> = std::env::args().collect();
    args.iter().position(|a| a == name).and_then(|i| args.get(i + 1)).cloned()
}

fn main() {
    let url = arg("--url").unwrap_or_else(|| "http://127.0.0.1:1/".to_string());
    let maximized = std::env::args().any(|a| a == "--maximized");
    let size: (f64, f64) = arg("--size")
        .and_then(|s| {
            let mut it = s.split('x').filter_map(|v| v.parse::<f64>().ok());
            Some((it.next()?, it.next()?))
        })
        .unwrap_or((1400.0, 880.0));
    tauri::Builder::default()
        .setup(move |app| {
            let u: tauri::Url = url.parse().expect("bad --url");
            let w = WebviewWindowBuilder::new(app, "main", WebviewUrl::External(u))
                .title("Reel Studio")
                .inner_size(size.0, size.1)
                .min_inner_size(980.0, 620.0)
                .maximized(maximized)
                .build()?;
            let _ = w.set_focus();
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("Reel Studio's window couldn't start");
}
