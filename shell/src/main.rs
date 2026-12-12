// Chimpanzee's window. It opens at once with a "Starting…" screen (--splash) and moves to Chimpanzee's local page
// (--url) as soon as the engine (Python) answers. Size, position and maximised state are remembered between runs.
// Anything that goes wrong is written to %LOCALAPPDATA%\Reel Studio\logs\window.log (--log overrides).
// Web links (window.open, or a link that would leave Chimpanzee's page) open in the user's browser from here: on Windows
// only the program in front may bring another program to the front, and that's this window, not the engine behind it.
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

/// an http(s) page that isn't Chimpanzee's own (its page is on 127.0.0.1; the starting screen is tauri.localhost)
fn is_external(u: &tauri::Url) -> bool {
    matches!(u.scheme(), "http" | "https")
        && !matches!(u.host_str(), None | Some("127.0.0.1") | Some("localhost") | Some("[::1]") | Some("tauri.localhost"))
}

/// open a web page in the user's browser, and let it come to the front
fn open_in_browser(url: String) {
    log(&format!("opening {url} in the browser"));
    std::thread::spawn(move || {
        #[cfg(windows)]
        unsafe {
            use windows::core::{w, HSTRING};
            use windows::Win32::System::Com::{CoInitializeEx, COINIT_APARTMENTTHREADED, COINIT_DISABLE_OLE1DDE};
            use windows::Win32::UI::Shell::ShellExecuteW;
            use windows::Win32::UI::WindowsAndMessaging::{AllowSetForegroundWindow, ASFW_ANY, SW_SHOWNORMAL};
            let _ = CoInitializeEx(None, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE);
            let _ = AllowSetForegroundWindow(ASFW_ANY);
            let r = ShellExecuteW(None, w!("open"), &HSTRING::from(url.as_str()), None, None, SW_SHOWNORMAL);
            if (r.0 as isize) <= 32 {
                log(&format!("couldn't open {url} (error {})", r.0 as isize));
            }
        }
        #[cfg(not(windows))]
        {
            let opener = if cfg!(target_os = "macos") { "open" } else { "xdg-open" };
            if let Err(e) = std::process::Command::new(opener).arg(&url).spawn() {
                log(&format!("couldn't open {url}: {e}"));
            }
        }
    });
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
            // __RS_OPENER tells the page that web links it opens with window.open go to the browser from here
            let init = format!("window.__RS_TARGET = {:?}; window.__RS_THEME = {:?}; window.__RS_OPENER = 1;", url, theme);
            // the last window's WebView2 can take a few seconds to let go of its folder: keep trying for ~15 s
            let make = |target: WebviewUrl| {
                let mut tries = 0;
                loop {
                    let r = WebviewWindowBuilder::new(app, "main", target.clone())
                        .title("Chimpanzee")
                        .inner_size(1400.0, 880.0)
                        .min_inner_size(980.0, 620.0)
                        .initialization_script(&init)
                        .on_navigation(|u| {
                            if is_external(u) {
                                open_in_browser(u.to_string());
                                return false;
                            }
                            true
                        })
                        .on_new_window(|u, _features| {
                            if is_external(&u) {
                                open_in_browser(u.to_string());
                            }
                            tauri::webview::NewWindowResponse::Deny
                        })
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
