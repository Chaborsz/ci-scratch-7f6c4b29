use std::fs::OpenOptions;
use std::io::Write;
use std::sync::atomic::{AtomicBool, Ordering};
use raw_window_handle::{HasWindowHandle, RawWindowHandle};
use windows::core::{implement, Ref, Result};
use windows::Win32::Foundation::{HWND, POINTL};
use windows::Win32::System::Com::{IDataObject, FORMATETC, DVASPECT_CONTENT, TYMED_HGLOBAL};
use windows::Win32::System::Ole::{IDropTarget, IDropTarget_Impl, DROPEFFECT, DROPEFFECT_COPY, DROPEFFECT_NONE, CF_HDROP, RegisterDragDrop, RevokeDragDrop};
use windows::Win32::System::SystemServices::MODIFIERKEYS_FLAGS;
use winit::application::ApplicationHandler;
use winit::dpi::LogicalSize;
use winit::event::WindowEvent;
use winit::event_loop::{ActiveEventLoop, ControlFlow, EventLoop};
use winit::platform::windows::WindowAttributesExtWindows;
use winit::window::{Window, WindowId};

fn trace(s: &str) {
    if let Ok(mut f) = OpenOptions::new().create(true).append(true).open("COM-Probe.log") {
        let _ = writeln!(f, "{}", s);
    }
}
fn filedrop(data: &Ref<IDataObject>) -> bool {
    let Ok(data) = data.ok() else { return false; };
    let fmt = FORMATETC {
        cfFormat: CF_HDROP.0 as u16,
        ptd: std::ptr::null_mut(),
        dwAspect: DVASPECT_CONTENT.0 as u32,
        lindex: -1,
        tymed: TYMED_HGLOBAL.0 as u32,
    };
    unsafe { data.QueryGetData(&fmt).is_ok() }
}
#[implement(IDropTarget)]
struct Receiver {
    valid: AtomicBool,
}
#[allow(non_snake_case)]
impl IDropTarget_Impl for Receiver_Impl {
    fn DragEnter(&self, data: Ref<IDataObject>, _: MODIFIERKEYS_FLAGS, _: &POINTL, effect: *mut DROPEFFECT) -> Result<()> {
        let valid = filedrop(&data);
        self.valid.store(valid, Ordering::Relaxed);
        trace(&format!("DragEnter filedrop={valid}"));
        unsafe { if !effect.is_null() { *effect = if valid && (*effect).0 & DROPEFFECT_COPY.0 != 0 { DROPEFFECT_COPY } else { DROPEFFECT_NONE }; } }
        Ok(())
    }
    fn DragOver(&self, _: MODIFIERKEYS_FLAGS, _: &POINTL, effect: *mut DROPEFFECT) -> Result<()> {
        trace("DragOver");
        unsafe { if !effect.is_null() { *effect = if self.valid.load(Ordering::Relaxed) && (*effect).0 & DROPEFFECT_COPY.0 != 0 { DROPEFFECT_COPY } else { DROPEFFECT_NONE }; } }
        Ok(())
    }
    fn DragLeave(&self) -> Result<()> {
        self.valid.store(false, Ordering::Relaxed);
        trace("DragLeave");
        Ok(())
    }
    fn Drop(&self, data: Ref<IDataObject>, _: MODIFIERKEYS_FLAGS, _: &POINTL, effect: *mut DROPEFFECT) -> Result<()> {
        let valid = filedrop(&data);
        trace(&format!("DragDrop filedrop={valid}"));
        self.valid.store(false, Ordering::Relaxed);
        unsafe { if !effect.is_null() { *effect = if valid && (*effect).0 & DROPEFFECT_COPY.0 != 0 { DROPEFFECT_COPY } else { DROPEFFECT_NONE }; } }
        Ok(())
    }
}
fn trace_style(hwnd: HWND, stage: &str) {
    use windows_sys::Win32::UI::WindowsAndMessaging::{GetWindowLongPtrW, GWL_EXSTYLE, WS_EX_ACCEPTFILES};
    let ex = unsafe { GetWindowLongPtrW(hwnd.0 as _, GWL_EXSTYLE) };
    trace(&format!("{stage} acceptfiles={} exstyle={:#010x}", ex & WS_EX_ACCEPTFILES as isize != 0, ex as u32));
}
fn target() -> IDropTarget {
    Receiver { valid: AtomicBool::new(false) }.into()
}
#[derive(Default)]
struct App {
    window: Option<Window>,
    receiver: Option<IDropTarget>,
    hwnd: Option<HWND>,
}
impl ApplicationHandler for App {
    fn resumed(&mut self, el: &ActiveEventLoop) {
        if self.window.is_some() { return; }
        let w = el.create_window(Window::default_attributes()
            .with_title("Winit + windows-rs COM probe")
            .with_inner_size(LogicalSize::new(640.0, 480.0))
            .with_drag_and_drop(false)).unwrap();
        let RawWindowHandle::Win32(h) = w.window_handle().unwrap().as_raw() else { panic!("not Win32") };
        let hwnd = HWND(h.hwnd.get() as _);
        let t = target();
        unsafe { RegisterDragDrop(hwnd, &t) }.expect("RegisterDragDrop");
        trace_style(hwnd, "registered");
        trace("ready mode=winit-com");
        self.hwnd = Some(hwnd);
        self.receiver = Some(t);
        self.window = Some(w);
    }
    fn window_event(&mut self, el: &ActiveEventLoop, _: WindowId, event: WindowEvent) {
        if let WindowEvent::Resized(_) = event {
            if let Some(hwnd) = self.hwnd { trace_style(hwnd, "resized"); }
        }
        if let WindowEvent::CloseRequested = event {
            if let Some(hwnd) = self.hwnd.take() { let _ = unsafe { RevokeDragDrop(hwnd) }; }
            self.receiver.take();
            trace("closed");
            el.exit();
        }
    }
}
fn native() {
    use windows_sys::Win32::Foundation::*;
    use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
    use windows_sys::Win32::UI::WindowsAndMessaging::*;
    unsafe extern "system" fn wndproc(h: windows_sys::Win32::Foundation::HWND, m: u32, w: WPARAM, l: LPARAM) -> LRESULT {
        match m {
            WM_CLOSE => {
                let _ = RevokeDragDrop(windows::Win32::Foundation::HWND(h as _));
                DestroyWindow(h);
                0
            }
            WM_DESTROY => { PostQuitMessage(0); 0 }
            _ => DefWindowProcW(h, m, w, l),
        }
    }
    unsafe {
        let name: Vec<u16> = "CGP_Native_COM_Probe".encode_utf16().chain(Some(0)).collect();
        let title: Vec<u16> = "Native Win32 + windows-rs COM probe".encode_utf16().chain(Some(0)).collect();
        let instance = GetModuleHandleW(std::ptr::null());
        let mut class: WNDCLASSW = std::mem::zeroed();
        class.lpfnWndProc = Some(wndproc);
        class.hInstance = instance;
        class.lpszClassName = name.as_ptr();
        class.hCursor = LoadCursorW(std::ptr::null_mut(), IDC_ARROW);
        class.hbrBackground = (6usize) as _;
        assert_ne!(RegisterClassW(&class), 0);
        let h = CreateWindowExW(0, name.as_ptr(), title.as_ptr(), WS_OVERLAPPEDWINDOW,
            CW_USEDEFAULT, CW_USEDEFAULT, 720, 520, std::ptr::null_mut(), std::ptr::null_mut(), instance, std::ptr::null());
        assert!(!h.is_null());
        let t = target();
        RegisterDragDrop(windows::Win32::Foundation::HWND(h as _), &t).expect("RegisterDragDrop");
        ShowWindow(h, SW_SHOW);
        trace_style(windows::Win32::Foundation::HWND(h as _), "registered");
        trace("ready mode=win32-com");
        let mut msg: MSG = std::mem::zeroed();
        loop {
            let status = GetMessageW(&mut msg, std::ptr::null_mut(), 0, 0);
            if status == 0 { break; }
            assert!(status > 0);
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        trace("closed");
    }
}
fn main() {
    let hr = unsafe { windows_sys::Win32::System::Ole::OleInitialize(std::ptr::null()) };
    trace(&format!("OleInitialize={hr:#010x}"));
    assert!(hr >= 0);
    if std::env::args().any(|x| x == "--native") {
        native();
    } else {
        let el = EventLoop::new().unwrap();
        el.set_control_flow(ControlFlow::Wait);
        el.run_app(&mut App::default()).unwrap();
    }
    unsafe { windows_sys::Win32::System::Ole::OleUninitialize() };
}
