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
            if hdrop.is_null() {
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
