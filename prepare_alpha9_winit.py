#!/usr/bin/env python3
"""Pin and repair Winit's Win32 OLE receiver. No privilege bypass."""
import hashlib
import io
from pathlib import Path
import sys
import tarfile
import urllib.request

root = Path(sys.argv[1]).resolve()
checksum = "a6755fa58a9f8350bd1e472d4c3fcc25f824ec358933bba33306d0b63df5978d"
archive = urllib.request.urlopen(
    "https://static.crates.io/crates/winit/winit-0.30.13.crate", timeout=90).read()
assert hashlib.sha256(archive).hexdigest() == checksum, "Winit crate integrity mismatch"
vendor = root.parent / "vendor-cgp"
vendor.mkdir(exist_ok=True)
with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
    tar.extractall(vendor, filter="data")
crate = vendor / "winit-0.30.13"
def edit(path, old, new):
    s = path.read_text(encoding="utf-8")
    assert s.count(old) == 1, f"Anchor mismatch: {path.name}: {old[:100]}"
    path.write_text(s.replace(old,new),encoding="utf-8",newline="\n")

p = crate / "src/platform_impl/windows/drop_handler.rs"
edit(p, 'use windows_sys::Win32::Foundation::{DV_E_FORMATETC, HWND, POINTL, S_OK};',
        'use windows_sys::Win32::Foundation::{DV_E_FORMATETC, E_NOINTERFACE, E_POINTER, HWND, POINTL, S_OK};')
edit(p, 'use windows_sys::Win32::System::Ole::{CF_HDROP, DROPEFFECT_COPY, DROPEFFECT_NONE};',
        'use windows_sys::Win32::System::Ole::{CF_HDROP, DROPEFFECT_COPY, DROPEFFECT_NONE, ReleaseStgMedium};')
edit(p, 'use windows_sys::Win32::UI::Shell::{DragFinish, DragQueryFileW, HDROP};',
        'use windows_sys::Win32::UI::Shell::{DragQueryFileW, HDROP};')
edit(p, '#[repr(C)]\npub struct FileDropHandlerData', '''// Opt-in trace: no paths, filenames, file data or UI text.
pub(super) fn cgp_ole_trace(stage: &str, detail: std::fmt::Arguments<'_>) {
    use std::io::Write;
    static PATH: std::sync::OnceLock<Option<PathBuf>> = std::sync::OnceLock::new();
    let Some(path) = PATH.get_or_init(|| std::env::var_os("CGP_NATIVE_DROP_TRACE")
        .filter(|p| !p.is_empty()).map(PathBuf::from)) else { return; };
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(path) {
        let _ = f.write_all(format!("{} ole.{} {}\\n", std::process::id(), stage, detail).as_bytes());
    }
}

#[repr(C)]
pub struct FileDropHandlerData''')
edit(p, '''        _this: *mut IUnknown,
        _riid: *const GUID,
        _ppvObject: *mut *mut c_void,
    ) -> HRESULT {
        // This function doesn't appear to be required for an {tick}IDropTarget{tick}.
        // An implementation would be nice however.
        unimplemented!();
    }'''.replace("{tick}", chr(96)), '''        this: *mut IUnknown,
        riid: *const GUID,
        ppvObject: *mut *mut c_void,
    ) -> HRESULT {
        if ppvObject.is_null() { return E_POINTER; }
        unsafe { *ppvObject = ptr::null_mut(); }
        if riid.is_null() || this.is_null() { return E_POINTER; }
        let iid = unsafe { &*riid };
        // IID_IUnknown = 00000000-0000-0000-C000-000000000046
        // IID_IDropTarget = 00000122-0000-0000-C000-000000000046
        let supported = (iid.data1 == 0 || iid.data1 == 0x122) &&
            iid.data2 == 0 && iid.data3 == 0 &&
            iid.data4 == [0xc0, 0, 0, 0, 0, 0, 0, 0x46];
        cgp_ole_trace("query_interface", format_args!("supported={}", supported));
        if !supported { return E_NOINTERFACE; }
        unsafe { *ppvObject = this.cast(); Self::AddRef(this); }
        S_OK
    }''')
edit(p, '''        use crate::event::WindowEvent::HoveredFile;
        let drop_handler = unsafe { Self::from_interface(this) };''', '''        use crate::event::WindowEvent::HoveredFile;
        cgp_ole_trace("enter", format_args!("callback=1"));
        let drop_handler = unsafe { Self::from_interface(this) };''')
edit(p, '''        drop_handler.cursor_effect =
            if drop_handler.hovered_is_valid { DROPEFFECT_COPY } else { DROPEFFECT_NONE };''','''        drop_handler.cursor_effect =
            if drop_handler.hovered_is_valid && unsafe { *pdwEffect } & DROPEFFECT_COPY != 0 {
                DROPEFFECT_COPY
            } else { DROPEFFECT_NONE };
        cgp_ole_trace("enter_result", format_args!("valid={} effect={}", drop_handler.hovered_is_valid, drop_handler.cursor_effect));''')
edit(p, '''        use crate::event::WindowEvent::HoveredFileCancelled;
        let drop_handler''', '''        use crate::event::WindowEvent::HoveredFileCancelled;
        cgp_ole_trace("leave", format_args!("callback=1"));
        let drop_handler''')
edit(p, '''        _pdwEffect: *mut u32,
    ) -> HRESULT {
        use crate::event::WindowEvent::DroppedFile;''','''        pdwEffect: *mut u32,
    ) -> HRESULT {
        use crate::event::WindowEvent::DroppedFile;
        cgp_ole_trace("drop", format_args!("callback=1"));''')
edit(p, '''        let hdrop = unsafe {
            Self::iterate_filenames(pDataObj, |filename| {
                drop_handler.send_event(Event::WindowEvent {
                    window_id: RootWindowId(WindowId(drop_handler.window)),
                    event: DroppedFile(filename),
                });
            })
        };
        if let Some(hdrop) = hdrop {
            unsafe { DragFinish(hdrop) };
        }''','''        let allowed = unsafe { *pdwEffect } & DROPEFFECT_COPY != 0;
        let hdrop = if allowed {
            unsafe {
                Self::iterate_filenames(pDataObj, |filename| {
                    drop_handler.send_event(Event::WindowEvent {
                        window_id: RootWindowId(WindowId(drop_handler.window)),
                        event: DroppedFile(filename),
                    });
                })
            }
        } else { None };
        unsafe { *pdwEffect = if hdrop.is_some() { DROPEFFECT_COPY } else { DROPEFFECT_NONE }; }
        drop_handler.hovered_is_valid = false;
        drop_handler.cursor_effect = DROPEFFECT_NONE;
        cgp_ole_trace("drop_result", format_args!("valid={} allowed={}", hdrop.is_some(), allowed));''')
edit(p, ''') -> Option<HDROP>
    where''',''') -> Option<()>
    where''')
edit(p, '''        let drop_format = FORMATETC {''','''        if data_obj.is_null() {
            cgp_ole_trace("get_data", format_args!("null_object=1"));
            return None;
        }
        let drop_format = FORMATETC {''')
edit(p, '''        if get_data_result >= 0 {
            let hdrop = unsafe { medium.u.hGlobal as HDROP };''','''        cgp_ole_trace("get_data", format_args!("hresult={:#010x}", get_data_result as u32));
        if get_data_result >= 0 {
            if medium.tymed != TYMED_HGLOBAL as u32 {
                unsafe { ReleaseStgMedium(&mut medium) };
                cgp_ole_trace("bad_medium", format_args!("unexpected_type=1"));
                return None;
            }
            let hdrop = unsafe { medium.u.hGlobal as HDROP };
            if hdrop == 0 {
                unsafe { ReleaseStgMedium(&mut medium) };
                return None;
            }''')
edit(p, '''            for i in 0..item_count {''','''            cgp_ole_trace("files", format_args!("count={}", item_count));
            let mut valid = 0u32;
            for i in 0..item_count.min(32) {''')
edit(p, '''                let str_len = character_count + 1;''','''                if character_count == 0 || character_count > 32767 { continue; }
                let str_len = character_count + 1;''')
edit(p, '''                    DragQueryFileW(hdrop, i, path_buf.as_mut_ptr(), str_len as u32);
                    path_buf.set_len(str_len);''','''                    let copied = DragQueryFileW(hdrop, i, path_buf.as_mut_ptr(), str_len as u32);
                    if copied as usize != character_count { continue; }
                    path_buf.set_len(character_count);''')
edit(p, '''                callback(OsString::from_wide(&path_buf[0..character_count]).into());
            }

            Some(hdrop)''','''                callback(OsString::from_wide(&path_buf).into());
                valid += 1;
            }
            // GetData transfers a STGMEDIUM, not a WM_DROPFILES ownership token.
            // ReleaseStgMedium honors pUnkForRelease and must run on hover too.
            unsafe { ReleaseStgMedium(&mut medium) };
            (valid != 0).then_some(())''')
p = crate / "src/platform_impl/windows/window.rs"
edit(p, '''            assert_eq!(unsafe { RegisterDragDrop(win.window, handler_interface_ptr) }, S_OK);''',
        '''            let registration = unsafe { RegisterDragDrop(win.window, handler_interface_ptr) };
            super::drop_handler::cgp_ole_trace("register", format_args!(
                "ole_init={:#010x} hresult={:#010x}", ole_init_result as u32, registration as u32));
            assert_eq!(registration, S_OK);''')
# Use local patch for every Winit consumer, not just ServoShell.
p=root / "Cargo.toml"
edit(p, "[patch.crates-io]\n", '[patch.crates-io]\nwinit = { path = "../vendor-cgp/winit-0.30.13" }\n')
p=root / "Cargo.lock"
edit(p, f'name = "winit"\nversion = "0.30.13"\nsource = "registry+https://github.com/rust-lang/crates.io-index"\nchecksum = "{checksum}"\n',
        'name = "winit"\nversion = "0.30.13"\n')
print("PASS: exact Winit crate checksum and Win32 OLE fixes, locked local source")

# R8: optional legacy Explorer receiver. Never change UIPI or message filters.
# Use either IDropTarget or DragAcceptFiles, never both on the same window.
p = crate / "src/platform_impl/windows/window.rs"
edit(p, '''        let file_drop_handler = if self.attributes.platform_specific.drag_and_drop {''',
        '''        let cgp_legacy_drop = self.attributes.platform_specific.drag_and_drop &&
            std::env::var("CGP_NATIVE_DROP_MODE").as_deref() == Ok("legacy");
        if cgp_legacy_drop {
            unsafe { windows_sys::Win32::UI::Shell::DragAcceptFiles(win.window, 1) };
            super::drop_handler::cgp_ole_trace("legacy_register", format_args!("enabled=1"));
        }
        let file_drop_handler = if self.attributes.platform_specific.drag_and_drop && !cgp_legacy_drop {''')
edit(p, '''            _file_drop_handler: file_drop_handler,''',
        '''            _file_drop_handler: file_drop_handler,
            cgp_legacy_drop,''')
p = crate / "src/platform_impl/windows/event_loop.rs"
edit(p, '''    pub _file_drop_handler: Option<FileDropHandler>,''',
        '''    pub _file_drop_handler: Option<FileDropHandler>,
    pub cgp_legacy_drop: bool,''')
edit(p, '''impl WindowData {
    fn send_event''',
        '''// The Win32 release coordinate is in physical client pixels.
std::thread_local! {
    static CGP_LEGACY_DROP_POINT: Cell<Option<(isize, i32, i32)>> = const { Cell::new(None) };
}

/// Take the last legacy drop position for this window on the UI thread.
pub fn take_cgp_legacy_drop_point(hwnd: isize) -> Option<(i32, i32)> {
    CGP_LEGACY_DROP_POINT.with(|point| {
        let (owner, x, y) = point.get()?;
        if owner != hwnd { return None; }
        point.set(None);
        Some((x, y))
    })
}

impl WindowData {
    fn send_event''')
edit(p, '''        WM_DESTROY => {
            use crate::event::WindowEvent::Destroyed;
            unsafe { RevokeDragDrop(window) };''',
        '''        // Legacy path only: Windows supplies ownership of a WM_DROPFILES HDROP.
        // Unlike OLE GetData, this handle is released using DragFinish.
        windows_sys::Win32::UI::WindowsAndMessaging::WM_DROPFILES if userdata.cgp_legacy_drop => {
            use std::os::windows::ffi::OsStringExt;
            use windows_sys::Win32::UI::Shell::{DragFinish, DragQueryFileW, DragQueryPoint, HDROP};
            let hdrop = wparam as HDROP;
            if hdrop != 0 {
                let mut point = windows_sys::Win32::Foundation::POINT { x: 0, y: 0 };
                let client = unsafe { DragQueryPoint(hdrop, &mut point) } != 0;
                let count = unsafe { DragQueryFileW(hdrop, 0xffffffff, std::ptr::null_mut(), 0) };
                super::drop_handler::cgp_ole_trace("legacy_drop", format_args!(
                    "client={} count={}", client, count));
                let mut paths = Vec::new();
                if client {
                    for i in 0..count.min(32) {
                        let n = unsafe { DragQueryFileW(hdrop, i, std::ptr::null_mut(), 0) };
                        if n == 0 || n > 32767 { continue; }
                        let mut wide = vec![0u16; n as usize + 1];
                        let copied = unsafe { DragQueryFileW(hdrop, i, wide.as_mut_ptr(), n + 1) };
                        if copied != n { continue; }
                        paths.push(std::path::PathBuf::from(std::ffi::OsString::from_wide(&wide[..n as usize])));
                    }
                }
                unsafe { DragFinish(hdrop) };
                if !paths.is_empty() {
                    CGP_LEGACY_DROP_POINT.with(|p| p.set(Some((window as isize, point.x, point.y))));
                    for path in paths {
                        userdata.send_event(Event::WindowEvent {
                            window_id: RootWindowId(WindowId(window)),
                            event: WindowEvent::DroppedFile(path),
                        });
                    }
                }
            }
            result = ProcResult::Value(0);
        },
        WM_DESTROY => {
            use crate::event::WindowEvent::Destroyed;
            if userdata.cgp_legacy_drop {
                unsafe { windows_sys::Win32::UI::Shell::DragAcceptFiles(window, 0) };
                CGP_LEGACY_DROP_POINT.with(|p| {
                    if p.get().is_some_and(|(owner, _, _)| owner == window as isize) { p.set(None); }
                });
            } else {
                unsafe { RevokeDragDrop(window) };
            }''')
p = crate / "src/platform_impl/windows/mod.rs"
edit(p, "mod event_loop;\n", "mod event_loop;\npub use event_loop::take_cgp_legacy_drop_point;\n")
p = crate / "src/platform/windows.rs"
edit(p, "/// Window Handle type used by Win32 API\n",
        '''/// Retrieve the physical client release position of an opt-in legacy file drop.
pub fn take_cgp_legacy_drop_point(hwnd: isize) -> Option<(i32, i32)> {
    crate::platform_impl::take_cgp_legacy_drop_point(hwnd)
}

/// Window Handle type used by Win32 API
''')
p = root / "ports/servoshell/desktop/headed_window.rs"
edit(p, '''        servo::external_drag_trace("shell.ready", format_args!("r5=1 app_mode={}",
            std::env::var("CGP_APP_MODE").as_deref() == Ok("1")));''',
        '''        servo::external_drag_trace("shell.ready", format_args!("r8=1 app_mode={} legacy={}",
            std::env::var("CGP_APP_MODE").as_deref() == Ok("1"),
            std::env::var("CGP_NATIVE_DROP_MODE").as_deref() == Ok("legacy")));''')
edit(p, '''            self.external_drop_point.set(self.external_cursor_point());''',
        '''            let point = if std::env::var("CGP_NATIVE_DROP_MODE").as_deref() == Ok("legacy") {
                self.winit_window.window_handle().ok().and_then(|h| {
                    let RawWindowHandle::Win32(h) = h.as_raw() else { return None; };
                    let (x, y) = winit::platform::windows::take_cgp_legacy_drop_point(h.hwnd.get())?;
                    let mut point = Point2D::<f32, DevicePixel>::new(x as f32, y as f32);
                    point.y -= (self.toolbar_height() * self.hidpi_scale_factor()).0;
                    Some(point)
                })
            } else {
                self.external_cursor_point()
            };
            self.external_drop_point.set(point);''')
print("PASS: opt-in legacy Win32 drop receiver, actual release coordinates, unchanged security filters")

# R10: opt-in late OLE registration, after the rendering HWND and GUI exist.
# Legacy (proven on the user's computer) and normal OLE remain unchanged.
p = crate / "src/platform_impl/windows/definitions.rs"
s = p.read_text(encoding="utf-8")
assert s.count("pt: *const POINTL,") == 3, "IDropTarget ABI anchor"
p.write_text(s.replace("pt: *const POINTL,", "pt: POINTL,"), encoding="utf-8", newline="\n")
p = crate / "src/platform_impl/windows/drop_handler.rs"
s = p.read_text(encoding="utf-8")
assert s.count("_pt: *const POINTL,") == 3, "IDropTarget implementation ABI anchor"
p.write_text(s.replace("_pt: *const POINTL,", "_pt: POINTL,"), encoding="utf-8", newline="\n")

p = crate / "src/platform_impl/windows/window.rs"
edit(p, '''            let registration = unsafe { RegisterDragDrop(win.window, handler_interface_ptr) };
            super::drop_handler::cgp_ole_trace("register", format_args!(
                "ole_init={:#010x} hresult={:#010x}", ole_init_result as u32, registration as u32));
            assert_eq!(registration, S_OK);''',
        '''            if std::env::var("CGP_NATIVE_DROP_MODE").as_deref() == Ok("ole-late") {
                super::drop_handler::cgp_ole_trace("late_deferred", format_args!("ole_init={:#010x}", ole_init_result as u32));
            } else {
                let registration = unsafe { RegisterDragDrop(win.window, handler_interface_ptr) };
                super::drop_handler::cgp_ole_trace("register", format_args!(
                    "ole_init={:#010x} hresult={:#010x}", ole_init_result as u32, registration as u32));
                assert_eq!(registration, S_OK);
            }''')
edit(p, '''            cgp_legacy_drop,
            userdata_removed:''',
        '''            cgp_legacy_drop,
            cgp_late_attempted: Cell::new(false),
            cgp_late_registered: Cell::new(false),
            cgp_late_children: std::cell::RefCell::new(Vec::new()),
            userdata_removed:''')
p = crate / "src/platform_impl/windows/event_loop.rs"
edit(p, '''    pub cgp_legacy_drop: bool,
    pub userdata_removed:''',
        '''    pub cgp_legacy_drop: bool,
    pub cgp_late_attempted: Cell<bool>,
    pub cgp_late_registered: Cell<bool>,
    pub cgp_late_children: std::cell::RefCell<Vec<HWND>>,
    pub userdata_removed:''')
edit(p, '''impl WindowData {
    fn send_event''',
        '''fn cgp_child_property() -> Vec<u16> {
    "CGP.Servo.OleLate.Owner.20261217".encode_utf16().chain(std::iter::once(0)).collect()
}

// Only called on Winit's own UI thread with a live Winit window.
// Never replace existing drop targets or attach to other processes/threads.
pub unsafe fn activate_cgp_late_ole(hwnd: isize) {
    use windows_sys::Win32::System::Ole::RegisterDragDrop;
    use windows_sys::Win32::System::Threading::GetCurrentThreadId;
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        EnumChildWindows, GetWindowThreadProcessId, IsWindowVisible, SetPropW,
    };
    use super::drop_handler::cgp_ole_trace;
    if std::env::var("CGP_NATIVE_DROP_MODE").as_deref() != Ok("ole-late") { return; }
    if unsafe { GetWindowThreadProcessId(hwnd, std::ptr::null_mut()) } != unsafe { GetCurrentThreadId() } {
        return;
    }
    let ptr = unsafe { super::get_window_long(hwnd, GWL_USERDATA) } as *const WindowData;
    let Some(data) = (unsafe { ptr.as_ref() }) else { return; };
    let Some(handler) = data._file_drop_handler.as_ref() else { return; };
    if data.cgp_late_attempted.replace(true) { return; }
    let target = unsafe { &mut (*handler.data).interface as *mut _ as *mut std::ffi::c_void };
    let hr = unsafe { RegisterDragDrop(hwnd, target) };
    cgp_ole_trace("late_register", format_args!("hresult={:#010x}", hr as u32));
    if hr != 0 { return; }
    data.cgp_late_registered.set(true);
    unsafe extern "system" fn collect(child: HWND, context: LPARAM) -> i32 {
        let children = unsafe { &mut *(context as *mut Vec<HWND>) };
        if children.len() >= 64 { return 0; }
        children.push(child);
        1
    }
    let mut children = Vec::<HWND>::new();
    unsafe { EnumChildWindows(hwnd, Some(collect), &mut children as *mut _ as LPARAM) };
    let count = children.len();
    let key = cgp_child_property();
    let mut owned = Vec::new();
    for child in children {
        if unsafe { GetWindowThreadProcessId(child, std::ptr::null_mut()) } != unsafe { GetCurrentThreadId() } ||
           unsafe { IsWindowVisible(child) } == 0 {
            continue;
        }
        let hr = unsafe { RegisterDragDrop(child, target) };
        cgp_ole_trace("late_child_register", format_args!("hresult={:#010x}", hr as u32));
        if hr == 0 {
            // Mark only registrations made by this exact root. No stale HWND revocation.
            if unsafe { SetPropW(child, key.as_ptr(), target as isize) } != 0 {
                owned.push(child);
            } else {
                unsafe { RevokeDragDrop(child) };
            }
        }
    }
    cgp_ole_trace("late_children", format_args!("enumerated={} registered={}", count, owned.len()));
    *data.cgp_late_children.borrow_mut() = owned;
}

impl WindowData {
    fn send_event''')
edit(p, '''            } else {
                unsafe { RevokeDragDrop(window) };
            }
            userdata.send_event(Event::WindowEvent {
                window_id: RootWindowId(WindowId(window)),
                event: Destroyed,''',
        '''            } else {
                if userdata.cgp_late_attempted.get() {
                    use windows_sys::Win32::UI::WindowsAndMessaging::{GetPropW, RemovePropW};
                    let key = cgp_child_property();
                    if let Some(handler) = userdata._file_drop_handler.as_ref() {
                        let target = unsafe { &mut (*handler.data).interface as *mut _ as isize };
                        let children = std::mem::take(&mut *userdata.cgp_late_children.borrow_mut());
                        for child in children {
                            if unsafe { GetPropW(child, key.as_ptr()) } == target {
                                unsafe { RemovePropW(child, key.as_ptr()); RevokeDragDrop(child); }
                            }
                        }
                    }
                }
                if !userdata.cgp_late_attempted.get() || userdata.cgp_late_registered.get() {
                    unsafe { RevokeDragDrop(window) };
                }
            }
            userdata.send_event(Event::WindowEvent {
                window_id: RootWindowId(WindowId(window)),
                event: Destroyed,''')
p = crate / "src/platform_impl/windows/mod.rs"
edit(p, "pub use event_loop::take_cgp_legacy_drop_point;",
        "pub use event_loop::{activate_cgp_late_ole, take_cgp_legacy_drop_point};")
p = crate / "src/platform/windows.rs"
edit(p, "/// Retrieve the physical client release position of an opt-in legacy file drop.",
        '''/// Activate opt-in late OLE registration for a live Winit window.
///
/// # Safety
/// The caller must own this Winit window and call from its creating UI thread.
pub unsafe fn activate_cgp_late_ole(hwnd: isize) {
    unsafe { crate::platform_impl::activate_cgp_late_ole(hwnd) }
}

/// Retrieve the physical client release position of an opt-in legacy file drop.''')
p = root / "ports/servoshell/desktop/headed_window.rs"
edit(p, '''        #[cfg(target_os = "windows")]
        servo::external_drag_trace("shell.ready", format_args!("r8=1 app_mode={} legacy={}",
            std::env::var("CGP_APP_MODE").as_deref() == Ok("1"),
            std::env::var("CGP_NATIVE_DROP_MODE").as_deref() == Ok("legacy")));''',
        '''        #[cfg(target_os = "windows")]
        {
            if let Ok(handle) = winit_window.window_handle() &&
                let RawWindowHandle::Win32(handle) = handle.as_raw()
            {
                // This is the creating UI thread; render context and GUI are initialized.
                unsafe { winit::platform::windows::activate_cgp_late_ole(handle.hwnd.get()); }
            }
            servo::external_drag_trace("shell.ready", format_args!("r10=1 app_mode={} legacy={} late={}",
                std::env::var("CGP_APP_MODE").as_deref() == Ok("1"),
                std::env::var("CGP_NATIVE_DROP_MODE").as_deref() == Ok("legacy"),
                std::env::var("CGP_NATIVE_DROP_MODE").as_deref() == Ok("ole-late")));
        }''')
print("PASS: R10 exact POINTL ABI and post-render OLE receiver with owned child targets")

# R11: experimental hybrid mode. The established legacy-only mode is unchanged.
# No input hooks, no message-filter exceptions, no privilege changes.
p = crate / "src/platform_impl/windows/window.rs"
edit(p, '''        let cgp_legacy_drop = self.attributes.platform_specific.drag_and_drop &&
            std::env::var("CGP_NATIVE_DROP_MODE").as_deref() == Ok("legacy");
        if cgp_legacy_drop {
            unsafe { windows_sys::Win32::UI::Shell::DragAcceptFiles(win.window, 1) };
            super::drop_handler::cgp_ole_trace("legacy_register", format_args!("enabled=1"));
        }
        let file_drop_handler = if self.attributes.platform_specific.drag_and_drop && !cgp_legacy_drop {''',
        '''        let cgp_mode = std::env::var("CGP_NATIVE_DROP_MODE");
        let cgp_hybrid = self.attributes.platform_specific.drag_and_drop &&
            cgp_mode.as_deref() == Ok("hybrid");
        let cgp_legacy_drop = self.attributes.platform_specific.drag_and_drop &&
            (cgp_mode.as_deref() == Ok("legacy") || cgp_hybrid);
        if cgp_legacy_drop {
            unsafe { windows_sys::Win32::UI::Shell::DragAcceptFiles(win.window, 1) };
            super::drop_handler::cgp_ole_trace("legacy_register", format_args!("enabled=1 hybrid={}", cgp_hybrid));
        }
        let file_drop_handler = if self.attributes.platform_specific.drag_and_drop && (!cgp_legacy_drop || cgp_hybrid) {''')
edit(p, '''            if std::env::var("CGP_NATIVE_DROP_MODE").as_deref() == Ok("ole-late") {''',
        '''            if matches!(cgp_mode.as_deref(), Ok("ole-late" | "hybrid")) {''')
p = crate / "src/platform_impl/windows/event_loop.rs"
edit(p, '''    if std::env::var("CGP_NATIVE_DROP_MODE").as_deref() != Ok("ole-late") { return; }''',
        '''    if !matches!(std::env::var("CGP_NATIVE_DROP_MODE").as_deref(), Ok("ole-late" | "hybrid")) { return; }''')
edit(p, '''            } else {
                if userdata.cgp_late_attempted.get() {''',
        '''            }
            if userdata._file_drop_handler.is_some() {
                if userdata.cgp_late_attempted.get() {''')
# A legacy drop carries the actual client coordinate. OLE uses its normal route.
p = root / "ports/servoshell/desktop/headed_window.rs"
edit(p, '''            let point = if std::env::var("CGP_NATIVE_DROP_MODE").as_deref() == Ok("legacy") {
                self.winit_window.window_handle().ok().and_then(|h| {
                    let RawWindowHandle::Win32(h) = h.as_raw() else { return None; };
                    let (x, y) = winit::platform::windows::take_cgp_legacy_drop_point(h.hwnd.get())?;
                    let mut point = Point2D::<f32, DevicePixel>::new(x as f32, y as f32);
                    point.y -= (self.toolbar_height() * self.hidpi_scale_factor()).0;
                    Some(point)
                })
            } else {
                self.external_cursor_point()
            };
            self.external_drop_point.set(point);''',
        '''            let mode = std::env::var("CGP_NATIVE_DROP_MODE");
            let legacy_point = if matches!(mode.as_deref(), Ok("legacy" | "hybrid")) {
                self.winit_window.window_handle().ok().and_then(|h| {
                    let RawWindowHandle::Win32(h) = h.as_raw() else { return None; };
                    let (x, y) = winit::platform::windows::take_cgp_legacy_drop_point(h.hwnd.get())?;
                    let mut point = Point2D::<f32, DevicePixel>::new(x as f32, y as f32);
                    point.y -= (self.toolbar_height() * self.hidpi_scale_factor()).0;
                    Some(point)
                })
            } else { None };
            let point = if mode.as_deref() == Ok("legacy") || legacy_point.is_some() {
                legacy_point
            } else {
                self.external_cursor_point()
            };
            servo::external_drag_trace("shell.drop_source", format_args!("legacy={}", legacy_point.is_some()));
            self.external_drop_point.set(point);''')
edit(p, '''            servo::external_drag_trace("shell.ready", format_args!("r10=1 app_mode={} legacy={} late={}",
                std::env::var("CGP_APP_MODE").as_deref() == Ok("1"),
                std::env::var("CGP_NATIVE_DROP_MODE").as_deref() == Ok("legacy"),
                std::env::var("CGP_NATIVE_DROP_MODE").as_deref() == Ok("ole-late")));''',
        '''            let mode = std::env::var("CGP_NATIVE_DROP_MODE");
            servo::external_drag_trace("shell.ready", format_args!("r11=1 app_mode={} legacy={} late={} hybrid={}",
                std::env::var("CGP_APP_MODE").as_deref() == Ok("1"),
                matches!(mode.as_deref(), Ok("legacy" | "hybrid")),
                matches!(mode.as_deref(), Ok("ole-late" | "hybrid")),
                mode.as_deref() == Ok("hybrid")));''')
print("PASS: R11 experimental hybrid registration and source-specific release coordinates")

# R12: don't advertise legacy WM_DROPFILES in pure OLE modes.
# Winit 0.30.13 adds WS_EX_ACCEPTFILES unconditionally in to_window_styles,
# even when its window attributes disable drag_and_drop. Style recomputation
# during resize/visibility changes must also preserve the chosen receiver.
p = crate / "src/platform_impl/windows/window_state.rs"
edit(p, "        let mut style_ex = WS_EX_WINDOWEDGE | WS_EX_ACCEPTFILES;",
        '''        let mut style_ex = WS_EX_WINDOWEDGE;
        if matches!(std::env::var("CGP_NATIVE_DROP_MODE").as_deref(), Ok("legacy" | "hybrid")) {
            style_ex |= WS_EX_ACCEPTFILES;
        }''')
p = crate / "src/platform_impl/windows/window.rs"
edit(p, '''                let registration = unsafe { RegisterDragDrop(win.window, handler_interface_ptr) };
                super::drop_handler::cgp_ole_trace("register", format_args!(''',
        '''                let registration = unsafe { RegisterDragDrop(win.window, handler_interface_ptr) };
                let ex_style = unsafe { super::get_window_long(win.window, windows_sys::Win32::UI::WindowsAndMessaging::GWL_EXSTYLE) };
                super::drop_handler::cgp_ole_trace("receiver_style", format_args!(
                    "acceptfiles={}", ex_style & windows_sys::Win32::UI::WindowsAndMessaging::WS_EX_ACCEPTFILES as isize != 0));
                super::drop_handler::cgp_ole_trace("register", format_args!(''')
p = crate / "src/platform_impl/windows/event_loop.rs"
edit(p, '''    let hr = unsafe { RegisterDragDrop(hwnd, target) };
    cgp_ole_trace("late_register", format_args!("hresult={:#010x}", hr as u32));''',
        '''    let hr = unsafe { RegisterDragDrop(hwnd, target) };
    let ex_style = unsafe { super::get_window_long(hwnd, windows_sys::Win32::UI::WindowsAndMessaging::GWL_EXSTYLE) };
    cgp_ole_trace("receiver_style", format_args!("acceptfiles={}",
        ex_style & windows_sys::Win32::UI::WindowsAndMessaging::WS_EX_ACCEPTFILES as isize != 0));
    cgp_ole_trace("late_register", format_args!("hresult={:#010x}", hr as u32));''')
p = crate / "src/platform_impl/windows/drop_handler.rs"
edit(p, '''        cgp_ole_trace("enter", format_args!("callback=1"));
        let drop_handler = unsafe { Self::from_interface(this) };''',
        '''        cgp_ole_trace("enter", format_args!("callback=1"));
        let drop_handler = unsafe { Self::from_interface(this) };
        let ex_style = unsafe { super::get_window_long(drop_handler.window, windows_sys::Win32::UI::WindowsAndMessaging::GWL_EXSTYLE) };
        cgp_ole_trace("enter_style", format_args!("acceptfiles={}",
            ex_style & windows_sys::Win32::UI::WindowsAndMessaging::WS_EX_ACCEPTFILES as isize != 0));''')
p = root / "ports/servoshell/desktop/headed_window.rs"
edit(p, 'format_args!("r11=1 app_mode={} legacy={} late={} hybrid={}",',
        'format_args!("r12=1 app_mode={} legacy={} late={} hybrid={}",')
print("PASS: R12 mutually exclusive legacy style in OLE-only modes, including recomputation")

# R13: preserve native POINTL hover coordinates and diagnose actual delivery latency.
# No page injection, no changes to protected data, no changes to release routing.
p = crate / "src/platform_impl/windows/drop_handler.rs"
edit(p, '''// Opt-in trace: no paths, filenames, file data or UI text.''',
        '''// Retain only the last native hover coordinate, on the creating UI thread.
std::thread_local! {
    static CGP_HOVER_POINT: std::cell::Cell<Option<(isize, i32, i32)>> = const { std::cell::Cell::new(None) };
}
fn cgp_set_hover_point(hwnd: HWND, pt: POINTL) {
    use windows_sys::Win32::Foundation::POINT;
    use windows_sys::Win32::Graphics::Gdi::ScreenToClient;
    let mut point = POINT { x: pt.x, y: pt.y };
    if unsafe { ScreenToClient(hwnd, &mut point) } != 0 {
        CGP_HOVER_POINT.with(|p| p.set(Some((hwnd, point.x, point.y))));
    } else {
        cgp_clear_hover_point(hwnd);
    }
}
fn cgp_clear_hover_point(hwnd: HWND) {
    CGP_HOVER_POINT.with(|p| {
        if p.get().is_some_and(|(owner, _, _)| owner == hwnd) { p.set(None); }
    });
}
pub fn cgp_native_hover_point(hwnd: isize) -> Option<(i32, i32)> {
    CGP_HOVER_POINT.with(|p| {
        let (owner, x, y) = p.get()?;
        (owner == hwnd).then_some((x, y))
    })
}
// Opt-in trace: no paths, filenames, file data or UI text.''')
edit(p, '''        let ex_style = unsafe { super::get_window_long(drop_handler.window, windows_sys::Win32::UI::WindowsAndMessaging::GWL_EXSTYLE) };''',
        '''        cgp_set_hover_point(drop_handler.window, _pt);
        let ex_style = unsafe { super::get_window_long(drop_handler.window, windows_sys::Win32::UI::WindowsAndMessaging::GWL_EXSTYLE) };''')
edit(p, '''        let drop_handler = unsafe { Self::from_interface(this) };
        unsafe {
            *pdwEffect = drop_handler.cursor_effect;
        }''',
        '''        let drop_handler = unsafe { Self::from_interface(this) };
        cgp_set_hover_point(drop_handler.window, _pt);
        cgp_ole_trace("over", format_args!("valid={}", drop_handler.hovered_is_valid));
        unsafe {
            *pdwEffect = if *pdwEffect & DROPEFFECT_COPY != 0 { drop_handler.cursor_effect } else { DROPEFFECT_NONE };
        }''')
edit(p, '''        cgp_ole_trace("leave", format_args!("callback=1"));
        let drop_handler = unsafe { Self::from_interface(this) };''',
        '''        cgp_ole_trace("leave", format_args!("callback=1"));
        let drop_handler = unsafe { Self::from_interface(this) };
        cgp_clear_hover_point(drop_handler.window);''')
edit(p, '''        cgp_ole_trace("drop", format_args!("callback=1"));
        let drop_handler = unsafe { Self::from_interface(this) };''',
        '''        cgp_ole_trace("drop", format_args!("callback=1"));
        let drop_handler = unsafe { Self::from_interface(this) };
        cgp_clear_hover_point(drop_handler.window);''')
edit(p, '''        let _ = f.write_all(format!("{} ole.{} {}\\n", std::process::id(), stage, detail).as_bytes());''',
        '''        let ms = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
            .unwrap_or_default().as_millis();
        let _ = f.write_all(format!("{} ole.{} {} t_ms={}\\n", std::process::id(), stage, detail, ms).as_bytes());''')
p = crate / "src/platform_impl/windows/mod.rs"
edit(p, "mod drop_handler;\n", "mod drop_handler;\npub use drop_handler::cgp_native_hover_point;\n")
p = crate / "src/platform/windows.rs"
edit(p, "/// Retrieve the physical client release position of an opt-in legacy file drop.",
        '''/// Most recent native OLE hover coordinate in physical client pixels.
pub fn cgp_native_hover_point(hwnd: isize) -> Option<(i32, i32)> {
    crate::platform_impl::cgp_native_hover_point(hwnd)
}

/// Retrieve the physical client release position of an opt-in legacy file drop.''')
p = root / "ports/servoshell/desktop/headed_window.rs"
edit(p, '''        let Some(webview) = window.active_webview() else { return; };
        let rect: Rect<_, _> = webview.size().into();
        let point = self.external_cursor_point().filter(|p| rect.contains(*p) &&
            !self.has_active_dialog_for_webview(webview.id()));
        let paths = self.external_drag_paths.borrow();''',
        '''        let Some(webview) = window.active_webview() else {
            servo::external_drag_trace("shell.hover_tick", format_args!("active_view=false"));
            return;
        };
        let rect: Rect<_, _> = webview.size().into();
        let native = self.winit_window.window_handle().ok().and_then(|h| {
            let RawWindowHandle::Win32(h) = h.as_raw() else { return None; };
            let (x, y) = winit::platform::windows::cgp_native_hover_point(h.hwnd.get())?;
            let mut point = Point2D::<f32, DevicePixel>::new(x as f32, y as f32);
            point.y -= (self.toolbar_height() * self.hidpi_scale_factor()).0;
            Some(point)
        });
        let raw = native.or_else(|| self.external_cursor_point());
        let dialog = self.has_active_dialog_for_webview(webview.id());
        let point = raw.filter(|p| rect.contains(*p) && !dialog);
        let paths = self.external_drag_paths.borrow();
        servo::external_drag_trace("shell.hover_tick", format_args!(
            "active_view=true native={} point={} inside={} dialog={} count={}",
            native.is_some(), raw.is_some(), raw.is_some_and(|p| rect.contains(p)), dialog, paths.len()));''')
edit(p, '''        webview.notify_input_event(InputEvent::ExternalFileDrop {
            point: point.into(), phase,
            files: Self::external_drag_items(&paths, false),
        });''',
        '''        webview.notify_input_event(InputEvent::ExternalFileDrop {
            point: point.into(), phase,
            files: Self::external_drag_items(&paths, false),
        });
        servo::external_drag_trace("shell.hover_forward", format_args!("phase={:?} count={}", phase, paths.len()));
        // Let pending compositor frames present even during a stationary native drag.
        if phase == servo::ExternalFileDragPhase::Hover {
            self.winit_window.request_redraw();
        }''')
edit(p, 'format_args!("r12=1 app_mode={} legacy={} late={} hybrid={}",',
        'format_args!("r13=1 app_mode={} legacy={} late={} hybrid={}",')
p = root / "components/shared/embedder/input_events.rs"
edit(p, '''    let line = format!("{} {} {}\\n", std::process::id(), stage, detail);''',
        '''    let ms = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default().as_millis();
    let line = format!("{} {} {} t_ms={}\\n", std::process::id(), stage, detail, ms);''')
p = root / "components/script/dom/document/document_event_handler.rs"
edit(p, '''        if phase != ExternalFileDragPhase::Hover || target.is_none() {
            embedder_traits::external_drag_trace("dom.route", format_args!(
                "phase={:?} target={} count={}", phase, target.is_some(), files.len()));
        }''',
        '''        embedder_traits::external_drag_trace("dom.route", format_args!(
            "phase={:?} target={} count={}", phase, target.is_some(), files.len()));''')
edit(p, '''                fire(cx, "dragenter", target, &transfer, old.as_deref());''',
        '''                let result = fire(cx, "dragenter", target, &transfer, old.as_deref());
                embedder_traits::external_drag_trace("dom.enter", format_args!(
                    "phase={:?} canceled={} count={}", phase,
                    result.contains(InputEventResult::DefaultPrevented), files.len()));''')
print("PASS: R13 native hover point, active redraw and redacted end-to-end timing")


# R14: opt-in OLE registration only after Servo has shown the completed GUI.
# R10's "ole-late" timing is preserved; this mode isolates the visibility transition.
p = crate / "src/platform_impl/windows/window.rs"
edit(p, '''if matches!(cgp_mode.as_deref(), Ok("ole-late" | "hybrid")) {''',
        '''if matches!(cgp_mode.as_deref(), Ok("ole-late" | "hybrid" | "ole-visible")) {''')
p = crate / "src/platform_impl/windows/window.rs"
edit(p, '''super::drop_handler::cgp_ole_trace("late_deferred", format_args!("ole_init={:#010x}", ole_init_result as u32));''',
        '''let visible_mode = cgp_mode.as_deref() == Ok("ole-visible");
                super::drop_handler::cgp_ole_trace(if visible_mode { "visible_deferred" } else { "late_deferred" },
                    format_args!("ole_init={:#010x}", ole_init_result as u32));''')
p = crate / "src/platform_impl/windows/event_loop.rs"
edit(p, '''if !matches!(std::env::var("CGP_NATIVE_DROP_MODE").as_deref(), Ok("ole-late" | "hybrid")) { return; }''',
        '''if !matches!(std::env::var("CGP_NATIVE_DROP_MODE").as_deref(), Ok("ole-late" | "hybrid" | "ole-visible")) { return; }''')
edit(p, '''    cgp_ole_trace("late_register", format_args!("hresult={:#010x}", hr as u32));''',
        '''    let visible_mode = std::env::var("CGP_NATIVE_DROP_MODE").as_deref() == Ok("ole-visible");
    cgp_ole_trace(if visible_mode { "visible_register" } else { "late_register" },
        format_args!("hresult={:#010x}", hr as u32));''')
p = root / "ports/servoshell/desktop/headed_window.rs"
edit(p, '''        let gui = RefCell::new(Gui::new(
            &winit_window,
            event_loop,
            event_loop_proxy.clone(),
            rendering_context.clone(),
            initial_url,
            servoshell_preferences.device_pixel_ratio_override,
        ));

        let tooltip_timer = TooltipTimer::new(''',
        '''        let gui = RefCell::new(Gui::new(
            &winit_window,
            event_loop,
            event_loop_proxy.clone(),
            rendering_context.clone(),
            initial_url,
            servoshell_preferences.device_pixel_ratio_override,
        ));

        // Gui::new finishes AccessKit setup and calls set_visible(true).
        // Register only after that transition, on the window's creating UI thread.
        #[cfg(target_os = "windows")]
        if std::env::var("CGP_NATIVE_DROP_MODE").as_deref() == Ok("ole-visible") {
            if let Ok(handle) = winit_window.window_handle() {
                if let RawWindowHandle::Win32(handle) = handle.as_raw() {
                    servo::external_drag_trace("shell.visible", format_args!("shown=true"));
                    unsafe { winit::platform::windows::activate_cgp_late_ole(handle.hwnd.get()); }
                }
            }
        }

        let tooltip_timer = TooltipTimer::new(''')
edit(p, '''format_args!("r13=1 app_mode={} legacy={} late={} hybrid={}",''',
        '''format_args!("r14=1 app_mode={} legacy={} late={} hybrid={} visible={}",''')
edit(p, '''                mode.as_deref() == Ok("hybrid")));''',
        '''                mode.as_deref() == Ok("hybrid"),
                mode.as_deref() == Ok("ole-visible")));''')
print("PASS: R14 preparation anchors installed");
