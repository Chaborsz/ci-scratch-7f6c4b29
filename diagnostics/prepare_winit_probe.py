#!/usr/bin/env python3
"""Build a standalone probe from the exact R11 Winit OLE implementation."""
from pathlib import Path
import sys

root = Path.cwd()
source = root / "prepare_alpha9_winit.py"
s = source.read_text(encoding="utf-8")
anchor = "# Use local patch for every Winit consumer, not just ServoShell."
assert s.count(anchor) == 1
# Apply the same checksum-pinned receiver repairs as Servo, without fetching Servo.
dest = root / "winit-probe"
dest.mkdir(exist_ok=True)
sys.argv = [str(source), str(dest)]
exec(compile(s.split(anchor)[0], str(source), "exec"), {})
crate = root / "vendor-cgp" / "winit-0.30.13"
for rel, old in [
    ("src/platform_impl/windows/definitions.rs", "pt: *const POINTL,"),
    ("src/platform_impl/windows/drop_handler.rs", "_pt: *const POINTL,"),
]:
    p = crate / rel
    text = p.read_text(encoding="utf-8")
    assert text.count(old) == 3
    p.write_text(text.replace(old, old.replace("*const ", "")), encoding="utf-8")
(dest / "src").mkdir(exist_ok=True)
(dest / "Cargo.toml").write_text('''[package]
name = "cgp-winit-ole-probe"
version = "0.1.0"
edition = "2021"

[dependencies]
winit = { path = "../vendor-cgp/winit-0.30.13", default-features = false, features = ["rwh_06"] }
''', encoding="utf-8")
(dest / "src/main.rs").write_text(r'''
use std::fs::OpenOptions;
use std::io::Write;
use std::time::{SystemTime, UNIX_EPOCH};
use winit::application::ApplicationHandler;
use winit::dpi::LogicalSize;
use winit::event::WindowEvent;
use winit::event_loop::{ActiveEventLoop, ControlFlow, EventLoop};
use winit::window::{Window, WindowId};

fn trace(stage: &str) {
    let now = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_millis();
    if let Ok(mut f) = OpenOptions::new().create(true).append(true).open("Winit-Probe.log") {
        let _ = writeln!(f, "{} {}", now, stage);
    }
}
#[derive(Default)]
struct Probe { window: Option<Window> }
impl ApplicationHandler for Probe {
    fn resumed(&mut self, event_loop: &ActiveEventLoop) {
        if self.window.is_none() {
            self.window = Some(event_loop.create_window(
                Window::default_attributes()
                    .with_title("Winit 0.30.13 OLE probe - drag a local file here")
                    .with_inner_size(LogicalSize::new(720.0, 520.0))
            ).expect("create window"));
            trace("ready");
        }
    }
    fn window_event(&mut self, event_loop: &ActiveEventLoop, _id: WindowId, event: WindowEvent) {
        match event {
            WindowEvent::HoveredFile(_) => trace("HoveredFile"),
            WindowEvent::HoveredFileCancelled => trace("HoveredFileCancelled"),
            WindowEvent::DroppedFile(_) => trace("DroppedFile"),
            WindowEvent::CloseRequested => { trace("closed"); event_loop.exit(); },
            _ => {}
        }
    }
}
fn main() {
    let event_loop = EventLoop::new().expect("event loop");
    event_loop.set_control_flow(ControlFlow::Wait);
    event_loop.run_app(&mut Probe::default()).expect("run");
}
''', encoding="utf-8")
(dest / "START-WINIT-PROBE.cmd").write_text(
    '@echo off\r\nsetlocal\r\ncd /d "%~dp0"\r\nset "CGP_NATIVE_DROP_MODE="\r\n'
    'set "CGP_NATIVE_DROP_TRACE=%~dp0Winit-OLE-Native.log"\r\n'
    'if exist "Winit-Probe.log" del /q "Winit-Probe.log"\r\n'
    'if exist "%CGP_NATIVE_DROP_TRACE%" del /q "%CGP_NATIVE_DROP_TRACE%"\r\n'
    'cgp-winit-ole-probe.exe\r\n', encoding="ascii", newline="")
print("PASS: standalone Winit receiver prepared; same pinned crate and COM corrections")
