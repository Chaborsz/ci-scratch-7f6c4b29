#!/usr/bin/env python3
"""Alpha.9 stage 2: bounded Windows external file drop, no JS injection."""
import argparse
from pathlib import Path
from prepare import git, check
from prepare_r2 import replace_once
from prepare_alpha9 import main as prepare_stage1

EVENTS = 'components/shared/embedder/input_events.rs'
HANDLER = 'components/script/dom/document/document_event_handler.rs'
DRAG = 'components/script/dom/event/dragevent.rs'
SHELL = 'ports/servoshell/desktop/headed_window.rs'
CARGO = 'ports/servoshell/Cargo.toml'
TRANSFER = 'components/script/dom/datatransfer/datatransfer.rs'
TRACING = 'components/constellation/tracing.rs'
BASE = {
    EVENTS: '4d6611dc09c54211de23cbf39e5aa7a57f01df91',
    HANDLER: 'fcc97a41000b3b59ff639b77926a45072dead2a6',
    CARGO: 'a534ce05bd9c99a4eeb5a85df1821e2225c19431',
    TRANSFER: 'bbbc883c61840db7001e4126bc0b0e135a4b950e',
    TRACING: '9483c5d11239d49ebe48b6e202da103e40bd0e94',
}

def edit(root, path, old, new, label):
    f = root / path
    f.write_bytes(replace_once(f.read_bytes(), old, new, label))

def main(destination):
    prepare_stage1(destination)
    root = Path(destination).resolve()
    before = set(git(root, 'diff', '--cached', '--name-only').splitlines())
    for path, sha in BASE.items():
        check(git(root, 'hash-object', path), sha, 'exact base ' + path)
    edit(root, TRACING, '                InputEvent::EditingAction(..) => target_variant!("EditingAction"),',
        '''                InputEvent::EditingAction(..) => target_variant!("EditingAction"),
                InputEvent::ExternalFileDrop { .. } => target_variant!("ExternalFileDrop"),''',
        'register native drop trace target')
    edit(root, EVENTS, '    EditingAction(ClipboardAction),',
        '''    EditingAction(ClipboardAction),
    /// A file explicitly released by the user over the native webview.
    ExternalFileDrop {
        point: WebViewPoint,
        name: String,
        mime_type: String,
        bytes: Vec<u8>,
    },''', 'external file input variant')
    edit(root, EVENTS, '            InputEvent::EditingAction(..) => None,',
        '''            InputEvent::EditingAction(..) => None,
            InputEvent::ExternalFileDrop { point, .. } => Some(*point),''', 'route file drop through hit testing')

    edit(root, DRAG, 'impl DragEventMethods<crate::DomTypeHolder> for DragEvent {',
        '''impl DragEvent {
    /// Dispatch is performed by the native input handler, not by page script.
    pub(crate) fn new_for_external_drop(
        cx: &mut JSContext,
        window: &Window,
        event_type: style::Atom,
        data_transfer: &DataTransfer,
        client_point: Point2D<i32, style_traits::CSSPixel>,
        page_point: Point2D<i32, style_traits::CSSPixel>,
        modifiers: keyboard_types::Modifiers,
    ) -> DomRoot<DragEvent> {
        let event = reflect_dom_object_with_proto(
            cx,
            Box::new(DragEvent {
                mouseevent: MouseEvent::new_inherited(),
                data_transfer: Some(Dom::from_ref(data_transfer)),
            }),
            window,
            None,
        );
        event.mouseevent.initialize_mouse_event(
            event_type,
            EventBubbles::Bubbles,
            EventCancelable::Cancelable,
            Some(window),
            0,
            client_point,
            client_point,
            page_point,
            modifiers,
            embedder_traits::MouseButton::None,
            MouseButtons::empty(),
            None,
            None,
        );
        event.upcast::<Event>().set_composed(true);
        event
    }
}

impl DragEventMethods<crate::DomTypeHolder> for DragEvent {''', 'native trusted event constructor')

    edit(root, TRANSFER, '    pub(crate) fn data_store(&self)', 
        '''    pub(crate) fn set_external_copy_effect(&self) {
        *self.effect_allowed.borrow_mut() = DOMString::from_static("copy").traced();
        *self.drop_effect.borrow_mut() = DOMString::from_static("copy").traced();
    }

    pub(crate) fn data_store(&self)''', 'initialize external copy operation')
    edit(root, HANDLER, '                InputEvent::MouseButton(mouse_button_event) => {',
        '''                InputEvent::ExternalFileDrop { ref name, ref mime_type, ref bytes, .. } => {
                    self.handle_external_file_drop(cx, &event, name, mime_type, bytes)
                },
                InputEvent::MouseButton(mouse_button_event) => {''', 'document dispatch branch')
    edit(root, HANDLER, '    fn handle_wheel_event(',
        '''    fn handle_external_file_drop(
        &self,
        cx: &mut JSContext,
        input_event: &ConstellationInputEvent,
        name: &str,
        mime_type: &str,
        bytes: &[u8],
    ) -> InputEventResult {
        use std::cell::RefCell;
        use std::rc::Rc;
        use crate::dom::datatransfer::DataTransfer;
        use crate::dom::event::dragevent::DragEvent;
        use crate::drag::drag_data_store::{DragDataStore, Kind, Mode};
        use crate::dom::bindings::codegen::Bindings::DataTransferBinding::DataTransferMethods;

        let Some(hit) = self.window.hit_test_from_input_event(cx, HitTestFlags::empty(), input_event) else {
            return InputEventResult::DispatchFailed;
        };
        let Some(element) = hit.node.inclusive_ancestors(ShadowIncluding::Yes)
            .find_map(DomRoot::downcast::<Element>) else {
            return InputEventResult::DispatchFailed;
        };
        let target = element.upcast::<EventTarget>();
        let client = hit.point_in_frame.to_i32();
        let page = hit.point_relative_to_initial_containing_block.to_i32();
        let make_store = |mode, payload: Vec<u8>| {
            let mut store = DragDataStore::new();
            store.set_mode(mode);
            if store.add(Kind::File {
                bytes: payload,
                name: DOMString::from(name),
                type_: mime_type.to_owned(),
            }).is_err() {
                return None;
            }
            Some(Rc::new(RefCell::new(Some(store))))
        };

        // No file content is placed in the protected dragenter/dragover store.
        // At this stage these negotiation events run at release, not during hover.
        let Some(protected) = make_store(Mode::Protected, Vec::new()) else {
            return InputEventResult::DispatchFailed;
        };
        let transfer = DataTransfer::new(cx, &self.window, Rc::clone(&protected));
        transfer.set_external_copy_effect();
        let enter = DragEvent::new_for_external_drop(cx, &self.window, "dragenter".into(),
            &transfer, client, page, input_event.active_keyboard_modifiers);
        enter.upcast::<Event>().fire(cx, target);
        let over = DragEvent::new_for_external_drop(cx, &self.window, "dragover".into(),
            &transfer, client, page, input_event.active_keyboard_modifiers);
        let accepted = !over.upcast::<Event>().fire(cx, target);
        if !accepted || transfer.DropEffect().to_string() == "none" {
            let leave = DragEvent::new_for_external_drop(cx, &self.window, "dragleave".into(),
                &transfer, client, page, input_event.active_keyboard_modifiers);
            leave.upcast::<Event>().fire(cx, target);
            let _ = protected.borrow_mut().take();
            return InputEventResult::default();
        }
        let _ = protected.borrow_mut().take();

        // The real file is available only to the synchronous trusted drop dispatch.
        let Some(readable) = make_store(Mode::ReadOnly, bytes.to_vec()) else {
            return InputEventResult::DispatchFailed;
        };
        let transfer = DataTransfer::new(cx, &self.window, Rc::clone(&readable));
        transfer.set_external_copy_effect();
        let drop_event = DragEvent::new_for_external_drop(cx, &self.window, "drop".into(),
            &transfer, client, page, input_event.active_keyboard_modifiers);
        let event = drop_event.upcast::<Event>();
        event.fire(cx, target);
        let _ = readable.borrow_mut().take();
        event.flags().into()
    }

    fn handle_wheel_event(''', 'protected negotiation and trusted drop')

    edit(root, CARGO, 'features = ["Win32_Graphics_Gdi", "Win32_System_Console"]',
        'features = ["Win32_Graphics_Gdi", "Win32_System_Console", "Win32_UI_WindowsAndMessaging"]',
        'Windows cursor API')
    edit(root, SHELL, '    /// Helper function to handle mouse move events.',
        '''    #[cfg(target_os = "windows")]
    fn handle_external_file_drop(&self, webview: &WebView, path: &std::path::Path) {
        use std::io::Read;
        use windows_sys::Win32::Foundation::POINT;
        use windows_sys::Win32::Graphics::Gdi::ScreenToClient;
        use windows_sys::Win32::UI::WindowsAndMessaging::GetCursorPos;
        const MAX_DROP_BYTES: u64 = 64 * 1024 * 1024;
        if self.has_active_dialog_for_webview(webview.id()) {
            return;
        }
        let Ok(handle) = self.winit_window.window_handle() else { return; };
        let RawWindowHandle::Win32(handle) = handle.as_raw() else { return; };
        let mut cursor = POINT { x: 0, y: 0 };
        // Windows OLE drag events do not guarantee a preceding CursorMoved.
        // Query the cursor at receipt and convert physical screen to client pixels.
        if unsafe { GetCursorPos(&mut cursor) } == 0 ||
            unsafe { ScreenToClient(handle.hwnd.get() as _, &mut cursor) } == 0 {
            return;
        }
        let mut point = Point2D::<f32, DevicePixel>::new(cursor.x as f32, cursor.y as f32);
        point.y -= (self.toolbar_height() * self.hidpi_scale_factor()).0;
        let rect: Rect<_, _> = webview.size().into();
        if !rect.contains(point) { return; }
        let Some(name) = path.file_name().and_then(|name| name.to_str()) else { return; };
        let Ok(file) = std::fs::File::open(path) else { return; };
        let Ok(meta) = file.metadata() else { return; };
        if !meta.is_file() || meta.len() > MAX_DROP_BYTES { return; }
        let mut bytes = Vec::new();
        if file.take(MAX_DROP_BYTES + 1).read_to_end(&mut bytes).is_err() ||
            bytes.len() as u64 > MAX_DROP_BYTES {
            return;
        }
        webview.notify_input_event(InputEvent::ExternalFileDrop {
            point: point.into(),
            name: name.to_owned(),
            mime_type: mime_guess::from_path(path).first_or_octet_stream().essence_str().to_owned(),
            bytes,
        });
    }

    /// Helper function to handle mouse move events.''', 'Windows native drop with current cursor and bounded file read')
    edit(root, SHELL, '        // Handle the event\n        let mut consumed = false;',
        '''        // Route explicit file releases before egui can consume them.
        #[cfg(target_os = "windows")]
        if let WindowEvent::DroppedFile(ref path) = event {
            if let Some(webview) = window.active_webview() {
                self.handle_external_file_drop(&webview, path);
            }
            return;
        }

        // Handle the event
        let mut consumed = false;''', 'intercept Windows release before GUI and local navigation')

    touched = {EVENTS, HANDLER, DRAG, SHELL, CARGO, TRANSFER, TRACING}
    git(root, 'add', '--', *sorted(touched))
    git(root, 'diff', '--cached', '--check')
    check(set(git(root, 'diff', '--cached', '--name-only').splitlines()), before | touched, 'stage 2 paths')
    check(git(root, 'diff', '--name-only'), '', 'stage 2 unstaged paths')
    print('PASS: staged external drop bridge; compilation and real OS test still required')

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('destination')
    main(parser.parse_args().destination)
