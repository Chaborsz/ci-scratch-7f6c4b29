#!/usr/bin/env python3
"""Alpha.9 R2: native Windows hover, grouped drop and cancellation; no JS injection."""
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
APP = 'ports/servoshell/desktop/app.rs'
LOOP = 'ports/servoshell/desktop/event_loop.rs'
SHELL_TRACING = 'ports/servoshell/desktop/tracing.rs'
PREFS = 'components/config/prefs.rs'
INPUT = 'components/script/dom/html/form_controls/htmlinputelement.rs'
ITEM = 'components/script/dom/datatransfer/datatransferitem.rs'
BASE = {
    EVENTS: '4d6611dc09c54211de23cbf39e5aa7a57f01df91',
    HANDLER: 'fcc97a41000b3b59ff639b77926a45072dead2a6',
    CARGO: 'a534ce05bd9c99a4eeb5a85df1821e2225c19431',
    TRANSFER: 'bbbc883c61840db7001e4126bc0b0e135a4b950e',
    TRACING: '9483c5d11239d49ebe48b6e202da103e40bd0e94',
    APP: '45ae22d45e8bf028dc28af40ad94e8ee197eed64',
    LOOP: '9051c80f60993b6d2e80d083f12ac75564c4eea1',
    SHELL_TRACING: '7b62b64e43398d133a287d9f24ff1a1d422609a4',
    PREFS: '290d7348de7dda3372efbbea0311cf065e0d3d38',
    INPUT: 'fb89f11250db670735e77961d779360e669e07f7',
    ITEM: '377baa3b7798997b7078622b2b9f2e1f439eb431',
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
    edit(root, PREFS, '            dom_entries_api_enabled: false,',
        '            dom_entries_api_enabled: true,',
        'enable native File and Directory Entries API for delegated upload consumers')
    edit(root, TRACING, '                InputEvent::EditingAction(..) => target_variant!("EditingAction"),',
        '''                InputEvent::EditingAction(..) => target_variant!("EditingAction"),
                InputEvent::ExternalFileDrop { .. } => target_variant!("ExternalFileDrop"),''',
        'register native drop trace target')
    edit(root, EVENTS, '    EditingAction(ClipboardAction),',
        '''    EditingAction(ClipboardAction),
    /// An external file drag over the native webview.
    ExternalFileDrop {
        point: WebViewPoint,
        phase: ExternalFileDragPhase,
        files: Vec<ExternalFileDragItem>,
    },''', 'external file input variant')
    edit(root, EVENTS, '/// An input event that is sent from the embedder to Servo.',
        '''/// Opt-in, local-only native drag trace. Callers supply fixed stage labels
/// and boolean/count metadata only, never paths, URLs, names or file bytes.
pub fn external_drag_trace(stage: &str, detail: std::fmt::Arguments<'_>) {
    use std::io::Write;
    static TRACE_PATH: std::sync::OnceLock<Option<std::path::PathBuf>> = std::sync::OnceLock::new();
    let Some(path) = TRACE_PATH.get_or_init(|| std::env::var_os("CGP_NATIVE_DROP_TRACE")
        .filter(|p| !p.is_empty()).map(std::path::PathBuf::from)) else {
        return;
    };
    let Ok(mut file) = std::fs::OpenOptions::new().create(true).append(true).open(path) else {
        return;
    };
    let line = format!("{} {} {}\\n", std::process::id(), stage, detail);
    let _ = file.write_all(line.as_bytes());
}

/// An input event that is sent from the embedder to Servo.''', 'opt-in redacted native drag trace')
    edit(root, EVENTS, '/// An input event that is sent from the embedder to Servo.',
        '''#[derive(Clone, Copy, Debug, Deserialize, MallocSizeOf, PartialEq, Serialize)]
pub enum ExternalFileDragPhase {
    Hover,
    Leave,
    Drop,
}

#[derive(Clone, Deserialize, MallocSizeOf, Serialize)]
pub struct ExternalFileDragItem {
    pub name: String,
    pub mime_type: String,
    pub bytes: Vec<u8>,
}

// Never dump private file contents into event tracing.
impl std::fmt::Debug for ExternalFileDragItem {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("ExternalFileDragItem").field("size", &self.bytes.len()).finish()
    }
}

/// An input event that is sent from the embedder to Servo.''', 'file drag phases and redacted payload')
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
        related_target: Option<&crate::dom::eventtarget::EventTarget>,
        point_in_target: Option<Point2D<f32, style_traits::CSSPixel>>,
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
        let cancelable = if event_type == *"dragleave" {
            EventCancelable::NotCancelable
        } else {
            EventCancelable::Cancelable
        };
        event.mouseevent.initialize_mouse_event(
            event_type,
            EventBubbles::Bubbles,
            cancelable,
            Some(window),
            0,
            client_point,
            client_point,
            page_point,
            modifiers,
            embedder_traits::MouseButton::Primary,
            MouseButtons::empty(),
            related_target,
            point_in_target,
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
    edit(root, TRANSFER, 'VALID_EFFECTS_ALLOWED.contains(&&*value.str())\n        {\n            *self.drop_effect.borrow_mut() = value.traced();',
        'VALID_EFFECTS_ALLOWED.contains(&&*value.str())\n        {\n            *self.effect_allowed.borrow_mut() = value.traced();',
        'fix effectAllowed setter writing dropEffect')
    edit(root, INPUT, '    pub(crate) fn handle_file_picker_response(',
        '''    /// Default action for a trusted operating-system file drop on this input.
    /// The event handler calls this only when the page did not cancel the drop.
    pub(crate) fn accepts_native_file_drop(&self, count: usize) -> bool {
        matches!(&*self.input_type(), InputType::File(..)) &&
            self.is_mutable() && self.upcast::<Node>().is_connected() && !self.Webkitdirectory() &&
            count > 0 && (self.Multiple() || count == 1)
    }

    pub(crate) fn apply_native_file_drop(
        &self,
        cx: &mut JSContext,
        files: &FileList,
        count: usize,
    ) {
        if !self.accepts_native_file_drop(count) || files.Length() as usize != count {
            return;
        }
        self.input_type().as_specific().set_files(files);
        self.value_changed(cx, true);
        self.fire_value_change_events(cx, ValueChangeEvents::Input | ValueChangeEvents::Change);
    }

    pub(crate) fn handle_file_picker_response(''', 'native file-input selection and trusted change events')
    edit(root, ITEM, '        self.item_kind()?.as_file(cx, &self.global())',
        '''        let file = self.item_kind()?.as_file(cx, &self.global());
        if file.is_some() {
            embedder_traits::external_drag_trace("dom.getAsFile", format_args!("ok=1"));
        }
        file''', 'trace successful item file retrieval without file data')
    edit(root, ITEM, '        Some(DomRoot::upcast::<FileSystemEntry>(entry))',
        '''        embedder_traits::external_drag_trace("dom.webkitGetAsEntry", format_args!("ok=1"));
        Some(DomRoot::upcast::<FileSystemEntry>(entry))''', 'trace successful file entry retrieval')
    edit(root, TRANSFER, '        FileList::new(cx, self.global().as_window(), files)',
        '''        if !files.is_empty() {
            embedder_traits::external_drag_trace("dom.files", format_args!("count={}", files.len()));
        }
        FileList::new(cx, self.global().as_window(), files)''', 'trace nonempty FileList retrieval')
    edit(root, HANDLER, '    current_hover_target: MutNullableDom<Element>,',
        '''    current_hover_target: MutNullableDom<Element>,
    external_drag_target: MutNullableDom<Element>,
    external_drag_accepted: Cell<bool>,''', 'external drag target and negotiated operation')
    edit(root, HANDLER, '            current_hover_target: Default::default(),',
        '''            current_hover_target: Default::default(),
            external_drag_target: Default::default(),
            external_drag_accepted: Cell::new(false),''', 'initialize external drag target')
    edit(root, HANDLER, '                InputEvent::MouseButton(mouse_button_event) => {',
        '''                InputEvent::ExternalFileDrop { phase, ref files, .. } => {
                    self.handle_external_file_drop(cx, &event, phase, files)
                },
                InputEvent::MouseButton(mouse_button_event) => {''', 'document dispatch branch')
    edit(root, HANDLER, '    fn handle_wheel_event(',
        '''    fn handle_external_file_drop(
        &self,
        cx: &mut JSContext,
        input_event: &ConstellationInputEvent,
        phase: embedder_traits::ExternalFileDragPhase,
        files: &[embedder_traits::ExternalFileDragItem],
    ) -> InputEventResult {
        use std::cell::RefCell;
        use std::rc::Rc;
        use embedder_traits::ExternalFileDragPhase;
        use crate::dom::datatransfer::DataTransfer;
        use crate::dom::event::dragevent::DragEvent;
        use crate::drag::drag_data_store::{DragDataStore, Kind, Mode};
        use crate::dom::bindings::codegen::Bindings::DataTransferBinding::DataTransferMethods;

        let hit = self.window.hit_test_from_input_event(cx, HitTestFlags::empty(), input_event);
        let client = hit.as_ref().map_or(Point2D::zero(), |hit| hit.point_in_frame.to_i32());
        let page = hit.as_ref().map_or(Point2D::zero(), |hit|
            hit.point_relative_to_initial_containing_block.to_i32());
        let point_in_target = hit.as_ref().map(|hit| hit.point_in_node);
        let target = if phase == ExternalFileDragPhase::Leave {
            None
        } else {
            hit.and_then(|hit| hit.node.inclusive_ancestors(ShadowIncluding::Yes)
                .find_map(DomRoot::downcast::<Element>))
        };
        if phase != ExternalFileDragPhase::Hover || target.is_none() {
            embedder_traits::external_drag_trace("dom.route", format_args!(
                "phase={:?} target={} count={}", phase, target.is_some(), files.len()));
        }
        let old = self.external_drag_target.get();
        let make_store = |mode| {
            let mut store = DragDataStore::new();
            store.set_mode(mode);
            for file in files {
                if store.add(Kind::File {
                    bytes: if mode == Mode::ReadOnly { file.bytes.clone() } else { Vec::new() },
                    name: DOMString::from(file.name.as_str()),
                    type_: file.mime_type.clone(),
                }).is_err() {
                    return None;
                }
            }
            Some(Rc::new(RefCell::new(Some(store))))
        };
        let Some(protected) = make_store(Mode::Protected) else {
            return InputEventResult::DispatchFailed;
        };
        let transfer = DataTransfer::new(cx, &self.window, Rc::clone(&protected));
        transfer.set_external_copy_effect();
        let fire = |cx: &mut JSContext, kind: &str, element: &Element,
                    data: &DataTransfer, related: Option<&Element>| {
            let event = DragEvent::new_for_external_drop(cx, &self.window, kind.into(),
                data, client, page, input_event.active_keyboard_modifiers,
                related.map(|element| element.upcast()), point_in_target);
            let event = event.upcast::<Event>();
            event.fire(cx, element.upcast());
            InputEventResult::from(event.flags())
        };
        let changed = old != target;
        if changed {
            self.external_drag_accepted.set(false);
            // HTML drag-and-drop changes target by entering the new element first,
            // then leaving the previous one. Both events carry the opposite target.
            // Leaving first temporarily empties delegated drop-zone target sets and
            // can remove an overlay before the new target is entered.
            self.external_drag_target.set(target.as_deref());
            if let Some(target) = target.as_deref() {
                fire(cx, "dragenter", target, &transfer, old.as_deref());
            }
            if let Some(old) = old.as_deref() {
                fire(cx, "dragleave", old, &transfer, target.as_deref());
            }
        }
        let Some(target) = target.as_deref() else {
            self.external_drag_accepted.set(false);
            let _ = protected.borrow_mut().take();
            return InputEventResult::default();
        };
        // File inputs are native default drop targets even when no script
        // listener calls preventDefault. Find only the actual hit ancestor.
        let default_input = target.upcast::<Node>().inclusive_ancestors(ShadowIncluding::Yes)
            .find_map(DomRoot::downcast::<HTMLInputElement>)
            .filter(|input| input.accepts_native_file_drop(files.len()));
        // The release uses the last negotiated operation instead of synthesizing
        // one more dragover on an unchanged target immediately before drop.
        let over = if phase != ExternalFileDragPhase::Drop || changed {
            let over = fire(cx, "dragover", target, &transfer, None);
            let canceled = over.contains(InputEventResult::DefaultPrevented);
            let accepted = if canceled {
                transfer.DropEffect().to_string() != "none"
            } else {
                default_input.is_some()
            };
            self.external_drag_accepted.set(accepted);
            if changed || phase == ExternalFileDragPhase::Drop || !accepted {
                let listener = target.upcast::<Node>().inclusive_ancestors(ShadowIncluding::Yes)
                    .any(|n| n.upcast::<EventTarget>().has_listeners_for(&"dragover".into())) ||
                    self.window.upcast::<EventTarget>().has_listeners_for(&"dragover".into());
                embedder_traits::external_drag_trace("dom.over", format_args!(
                    "canceled={} accepted={} default_input={} listener={}", canceled, accepted,
                    default_input.is_some(), listener));
            }
            over
        } else {
            InputEventResult::default()
        };
        let accepted = self.external_drag_accepted.get();
        let _ = protected.borrow_mut().take();
        if phase != ExternalFileDragPhase::Drop {
            return over;
        }
        self.external_drag_target.set(None);
        self.external_drag_accepted.set(false);
        embedder_traits::external_drag_trace("dom.release", format_args!(
            "accepted={} count={}", accepted, files.len()));
        if !accepted {
            let Some(store) = make_store(Mode::Protected) else {
                return InputEventResult::DispatchFailed;
            };
            let transfer = DataTransfer::new(cx, &self.window, Rc::clone(&store));
            fire(cx, "dragleave", target, &transfer, None);
            let _ = store.borrow_mut().take();
            return InputEventResult::default();
        }
        // Only the trusted drop exposes the actual file contents.
        let Some(readable) = make_store(Mode::ReadOnly) else {
            return InputEventResult::DispatchFailed;
        };
        let transfer = DataTransfer::new(cx, &self.window, Rc::clone(&readable));
        transfer.set_external_copy_effect();
        let result = fire(cx, "drop", target, &transfer, None);
        let canceled = result.contains(InputEventResult::DefaultPrevented);
        if !canceled {
            if let Some(input) = default_input {
                let selected = transfer.Files(cx);
                input.apply_native_file_drop(cx, &selected, files.len());
                embedder_traits::external_drag_trace("dom.default_file_input", format_args!("count={}", files.len()));
            }
        }
        embedder_traits::external_drag_trace("dom.drop", format_args!("canceled={} count={}", canceled, files.len()));
        let _ = readable.borrow_mut().take();
        result
    }

    fn handle_wheel_event(''', 'protected negotiation and trusted drop')

    edit(root, CARGO, 'features = ["Win32_Graphics_Gdi", "Win32_System_Console"]',
        'features = ["Win32_Graphics_Gdi", "Win32_System_Console", "Win32_UI_WindowsAndMessaging"]',
        'Windows cursor API')
    edit(root, SHELL_TRACING, '                Self::UserEvent(AppEvent::Waker) => target!("UserEvent(Waker)"),',
        '''                Self::UserEvent(AppEvent::Waker) => target!("UserEvent(Waker)"),
                #[cfg(target_os = "windows")]
                Self::UserEvent(AppEvent::ExternalDragTick(..)) => target!("UserEvent(ExternalDragTick)"),
                #[cfg(target_os = "windows")]
                Self::UserEvent(AppEvent::ExternalDropFlush(..)) => target!("UserEvent(ExternalDropFlush)"),''',
        'register external drag loop trace variants')
    edit(root, LOOP, '    RequestRepaint(ServoShellWindowId),',
        '''    RequestRepaint(ServoShellWindowId),
    #[cfg(target_os = "windows")]
    ExternalDragTick(ServoShellWindowId),
    #[cfg(target_os = "windows")]
    ExternalDropFlush(ServoShellWindowId),''', 'native drag event loop messages')
    edit(root, APP, '            AppEvent::RequestRepaint(window_id) => {',
        '''            #[cfg(target_os = "windows")]
            AppEvent::ExternalDragTick(window_id) => {
                if let Some(window) = state.window(window_id) &&
                    let Some(headed) = window.platform_window().as_headed_window()
                {
                    headed.external_drag_tick(&window);
                }
            },
            #[cfg(target_os = "windows")]
            AppEvent::ExternalDropFlush(window_id) => {
                if let Some(window) = state.window(window_id) &&
                    let Some(headed) = window.platform_window().as_headed_window()
                {
                    headed.external_drop_flush(&window);
                }
            },
            AppEvent::RequestRepaint(window_id) => {''', 'route native drag loop messages')
    edit(root, SHELL, '        debug!("Created window {:?}", winit_window.id());',
        '''        #[cfg(target_os = "windows")]
        servo::external_drag_trace("shell.ready", format_args!("r5=1 app_mode={}",
            std::env::var("CGP_APP_MODE").as_deref() == Ok("1")));
        debug!("Created window {:?}", winit_window.id());''', 'native trace startup marker')
    edit(root, SHELL, '    tooltip_timer: TooltipTimer,',
        '''    tooltip_timer: TooltipTimer,
    #[cfg(target_os = "windows")]
    external_drag_paths: RefCell<Vec<std::path::PathBuf>>,
    #[cfg(target_os = "windows")]
    external_drag_timer: RefCell<Option<std::sync::Arc<()>>>,
    #[cfg(target_os = "windows")]
    external_drag_point: Cell<Option<Point2D<f32, DevicePixel>>>,
    #[cfg(target_os = "windows")]
    external_drop_paths: RefCell<Vec<std::path::PathBuf>>,
    #[cfg(target_os = "windows")]
    external_drop_point: Cell<Option<Point2D<f32, DevicePixel>>>,
    #[cfg(target_os = "windows")]
    external_drop_view: Cell<Option<WebViewId>>,''', 'per-window drag session')
    edit(root, SHELL, '            tooltip_timer,',
        '''            tooltip_timer,
            #[cfg(target_os = "windows")]
            external_drag_paths: Default::default(),
            #[cfg(target_os = "windows")]
            external_drag_timer: Default::default(),
            #[cfg(target_os = "windows")]
            external_drag_point: Default::default(),
            #[cfg(target_os = "windows")]
            external_drop_paths: Default::default(),
            #[cfg(target_os = "windows")]
            external_drop_point: Default::default(),
            #[cfg(target_os = "windows")]
            external_drop_view: Default::default(),''', 'initialize drag session')
    edit(root, SHELL, '    /// Helper function to handle mouse move events.',
        '''    #[cfg(target_os = "windows")]
    fn external_cursor_point(&self) -> Option<Point2D<f32, DevicePixel>> {
        use windows_sys::Win32::Foundation::POINT;
        use windows_sys::Win32::Graphics::Gdi::ScreenToClient;
        use windows_sys::Win32::UI::WindowsAndMessaging::GetCursorPos;
        let handle = self.winit_window.window_handle().ok()?;
        let RawWindowHandle::Win32(handle) = handle.as_raw() else { return None; };
        let mut cursor = POINT { x: 0, y: 0 };
        if unsafe { GetCursorPos(&mut cursor) } == 0 ||
            unsafe { ScreenToClient(handle.hwnd.get() as _, &mut cursor) } == 0 {
            return None;
        }
        let mut point = Point2D::<f32, DevicePixel>::new(cursor.x as f32, cursor.y as f32);
        point.y -= (self.toolbar_height() * self.hidpi_scale_factor()).0;
        Some(point)
    }

    #[cfg(target_os = "windows")]
    fn external_drag_items(paths: &[std::path::PathBuf], read: bool) -> Vec<servo::ExternalFileDragItem> {
        use std::io::Read;
        const MAX_BYTES: u64 = 64 * 1024 * 1024;
        let mut remaining = MAX_BYTES;
        let mut items = Vec::new();
        for path in paths.iter().take(32) {
            let Some(name) = path.file_name() else { continue; };
            let mut bytes = Vec::new();
            if read {
                let Ok(file) = std::fs::File::open(path) else { continue; };
                let Ok(meta) = file.metadata() else { continue; };
                if !meta.is_file() || meta.len() > remaining { continue; }
                if file.take(remaining + 1).read_to_end(&mut bytes).is_err() ||
                    bytes.len() as u64 > remaining { continue; }
                remaining -= bytes.len() as u64;
            }
            items.push(servo::ExternalFileDragItem {
                name: name.to_string_lossy().into_owned(),
                mime_type: mime_guess::from_path(path).first_or_octet_stream().essence_str().to_owned(),
                bytes,
            });
        }
        items
    }

    #[cfg(target_os = "windows")]
    fn external_drag_cancel(&self, window: &ServoShellWindow) {
        servo::external_drag_trace("shell.cancel", format_args!("received=1"));
        let _ = self.external_drag_timer.borrow_mut().take();
        let paths = std::mem::take(&mut *self.external_drag_paths.borrow_mut());
        if let Some(point) = self.external_drag_point.take() &&
            let Some(webview) = window.active_webview()
        {
            webview.notify_input_event(InputEvent::ExternalFileDrop {
                point: point.into(),
                phase: servo::ExternalFileDragPhase::Leave,
                files: Self::external_drag_items(&paths, false),
            });
        }
    }

    #[cfg(target_os = "windows")]
    pub(crate) fn external_drag_tick(&self, window: &ServoShellWindow) {
        if self.external_drag_timer.borrow().is_none() { return; }
        let Some(webview) = window.active_webview() else { return; };
        let rect: Rect<_, _> = webview.size().into();
        let point = self.external_cursor_point().filter(|p| rect.contains(*p) &&
            !self.has_active_dialog_for_webview(webview.id()));
        let paths = self.external_drag_paths.borrow();
        let previous = self.external_drag_point.replace(point);
        let (phase, point) = match (point, previous) {
            (Some(point), _) => (servo::ExternalFileDragPhase::Hover, point),
            (None, Some(point)) => (servo::ExternalFileDragPhase::Leave, point),
            _ => return,
        };
        webview.notify_input_event(InputEvent::ExternalFileDrop {
            point: point.into(), phase,
            files: Self::external_drag_items(&paths, false),
        });
    }

    #[cfg(target_os = "windows")]
    fn external_drag_start(&self, window: &ServoShellWindow, path: std::path::PathBuf) {
        servo::external_drag_trace("shell.hovered_file", format_args!("received=1"));
        let mut paths = self.external_drag_paths.borrow_mut();
        if paths.len() < 32 && !paths.contains(&path) { paths.push(path); }
        drop(paths);
        if self.external_drag_timer.borrow().is_none() {
            let token = std::sync::Arc::new(());
            let weak = std::sync::Arc::downgrade(&token);
            *self.external_drag_timer.borrow_mut() = Some(token);
            let proxy = self.event_loop_proxy.clone();
            let id = self.id();
            // Winit's OLE DragOver callback does not expose motion events.
            // Poll only while the native drag is active; no permanent timer.
            thread::spawn(move || {
                while weak.strong_count() != 0 {
                    thread::sleep(Duration::from_millis(50));
                    if weak.strong_count() == 0 ||
                        proxy.send_event(AppEvent::ExternalDragTick(id)).is_err() { break; }
                }
            });
        }
        self.external_drag_tick(window);
    }

    #[cfg(target_os = "windows")]
    fn external_drop_queue(&self, window: &ServoShellWindow, path: std::path::PathBuf) {
        servo::external_drag_trace("shell.dropped_file", format_args!("received=1"));
        let _ = self.external_drag_timer.borrow_mut().take();
        let mut paths = self.external_drop_paths.borrow_mut();
        if paths.is_empty() {
            self.external_drop_point.set(self.external_cursor_point());
            self.external_drop_view.set(window.active_webview().map(|view| view.id()));
            let proxy = self.event_loop_proxy.clone();
            let id = self.id();
            // Winit emits one DroppedFile per path. Collect one OLE batch before dispatch.
            thread::spawn(move || {
                thread::sleep(Duration::from_millis(25));
                let _ = proxy.send_event(AppEvent::ExternalDropFlush(id));
            });
        }
        if paths.len() < 32 && !paths.contains(&path) { paths.push(path); }
    }

    #[cfg(target_os = "windows")]
    pub(crate) fn external_drop_flush(&self, window: &ServoShellWindow) {
        let paths = std::mem::take(&mut *self.external_drop_paths.borrow_mut());
        let point = self.external_drop_point.take();
        let view = self.external_drop_view.take();
        let Some(webview) = window.active_webview() else {
            servo::external_drag_trace("shell.reject", format_args!("no_active_view"));
            self.external_drag_cancel(window);
            return;
        };
        let rect: Rect<_, _> = webview.size().into();
        servo::external_drag_trace("shell.flush", format_args!(
            "count={} point={} inside={} same_view={} dialog={}", paths.len(), point.is_some(),
            point.is_some_and(|p| rect.contains(p)), view == Some(webview.id()),
            self.has_active_dialog_for_webview(webview.id())));
        let Some(point) = point.filter(|p| view == Some(webview.id()) && rect.contains(*p) &&
            !self.has_active_dialog_for_webview(webview.id())) else {
            self.external_drag_cancel(window);
            return;
        };
        let files = Self::external_drag_items(&paths, true);
        servo::external_drag_trace("shell.read", format_args!("count={}", files.len()));
        if files.is_empty() {
            self.external_drag_cancel(window);
            return;
        }
        self.external_drag_paths.borrow_mut().clear();
        self.external_drag_point.set(None);
        let count = files.len();
        webview.notify_input_event(InputEvent::ExternalFileDrop {
            point: point.into(),
            phase: servo::ExternalFileDragPhase::Drop,
            files,
        });
        servo::external_drag_trace("shell.forward", format_args!("count={}", count));
    }

    /// Helper function to handle mouse move events.''', 'Windows hover polling, grouped release and cleanup')
    edit(root, SHELL, '        // Handle the event\n        let mut consumed = false;',
        '''        // Keep native OLE events independent of egui's mouse consumption.
        #[cfg(target_os = "windows")]
        match event {
            WindowEvent::HoveredFile(ref path) => {
                self.external_drag_start(&window, path.clone());
                return;
            },
            WindowEvent::HoveredFileCancelled => {
                self.external_drag_cancel(&window);
                return;
            },
            WindowEvent::DroppedFile(ref path) => {
                self.external_drop_queue(&window, path.clone());
                return;
            },
            _ => {},
        }

        // Handle the event
        let mut consumed = false;''', 'native drag enter, cancel and release')

    touched = {EVENTS, HANDLER, DRAG, SHELL, CARGO, TRANSFER, TRACING, APP, LOOP, SHELL_TRACING, PREFS, INPUT, ITEM}
    git(root, 'add', '--', *sorted(touched))
    git(root, 'diff', '--cached', '--check')
    check(set(git(root, 'diff', '--cached', '--name-only').splitlines()), before | touched, 'stage 2 paths')
    check(git(root, 'diff', '--name-only'), '', 'stage 2 unstaged paths')
    print('PASS: staged external drop bridge; compilation and real OS test still required')

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('destination')
    main(parser.parse_args().destination)
