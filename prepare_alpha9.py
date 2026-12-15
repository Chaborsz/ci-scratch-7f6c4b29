#!/usr/bin/env python3
"""Alpha.9 stage 1: native DragEvent DOM interface, retaining exact Alpha.8."""
import argparse
from pathlib import Path
from prepare import git, check
from prepare_r2 import replace_once
from prepare_alpha5 import main as prepare_alpha8

MOD = 'components/script/dom/event/mod.rs'
RUST = 'components/script/dom/event/dragevent.rs'
IDL = 'components/script_bindings/webidls/DragEvent.webidl'
IDL_SOURCE = """/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */

// https://html.spec.whatwg.org/multipage/dnd.html#the-dragevent-interface
[Exposed=Window]
interface DragEvent : MouseEvent {
    constructor(DOMString type, optional DragEventInit eventInitDict = {});
    readonly attribute DataTransfer? dataTransfer;
};

dictionary DragEventInit : MouseEventInit {
    DataTransfer? dataTransfer = null;
};
"""
RUST_SOURCE = """/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */

use dom_struct::dom_struct;
use euclid::Point2D;
use js::context::JSContext;
use js::rust::HandleObject;
use script_bindings::reflector::reflect_dom_object_with_proto;
use script_traits::MouseButtons;

use crate::dom::bindings::codegen::Bindings::DragEventBinding::{DragEventInit, DragEventMethods};
use crate::dom::bindings::codegen::Bindings::MouseEventBinding::MouseEventMethods;
use crate::dom::bindings::inheritance::Castable;
use crate::dom::bindings::root::{Dom, DomRoot};
use crate::dom::bindings::str::DOMString;
use crate::dom::datatransfer::DataTransfer;
use crate::dom::event::{Event, EventBubbles, EventCancelable};
use crate::dom::mouseevent::MouseEvent;
use crate::dom::window::Window;

#[dom_struct]
pub(crate) struct DragEvent {
    mouseevent: MouseEvent,
    data_transfer: Option<Dom<DataTransfer>>,
}

impl DragEventMethods<crate::DomTypeHolder> for DragEvent {
    fn Constructor(
        cx: &mut JSContext,
        window: &Window,
        proto: Option<HandleObject>,
        event_type: DOMString,
        init: &DragEventInit,
    ) -> DomRoot<DragEvent> {
        let mouse = &init.parent;
        let event_init = &mouse.parent.parent.parent;
        let scroll_offset = window.scroll_offset(cx);
        let page_point = Point2D::new(
            scroll_offset.x as i32 + mouse.clientX,
            scroll_offset.y as i32 + mouse.clientY,
        );
        let event = reflect_dom_object_with_proto(
            cx,
            Box::new(DragEvent {
                mouseevent: MouseEvent::new_inherited(),
                data_transfer: init.dataTransfer.as_deref().map(Dom::from_ref),
            }),
            window,
            proto,
        );
        event.mouseevent.initialize_mouse_event(
            event_type.into(),
            EventBubbles::from(event_init.bubbles),
            EventCancelable::from(event_init.cancelable),
            mouse.parent.parent.view.as_deref(),
            mouse.parent.parent.detail,
            Point2D::new(mouse.screenX, mouse.screenY),
            Point2D::new(mouse.clientX, mouse.clientY),
            page_point,
            mouse.parent.modifiers(),
            mouse.button.into(),
            MouseButtons::from_bits_retain(mouse.buttons),
            mouse.relatedTarget.as_deref(),
            None,
        );
        event.upcast::<Event>().set_composed(event_init.composed);
        event
    }

    fn GetDataTransfer(&self) -> Option<DomRoot<DataTransfer>> {
        self.data_transfer.as_ref().map(|data| DomRoot::from_ref(&**data))
    }

    fn IsTrusted(&self) -> bool {
        self.mouseevent.IsTrusted()
    }
}
"""

def main(destination):
    prepare_alpha8(destination)
    root = Path(destination).resolve()
    before = set(git(root, 'diff', '--cached', '--name-only').splitlines())
    check(git(root, 'hash-object', MOD), 'c59d6a981cc28055dbc9e1f96ac680a2a85b961b', 'event module base')
    check(git(root, 'hash-object', 'components/script/dom/event/mouseevent.rs'), '8915427c2a57d41662b2375fdac6d0cc3dd57691', 'MouseEvent base')
    check(git(root, 'hash-object', 'components/script/dom/datatransfer/datatransfer.rs'), 'bbbc883c61840db7001e4126bc0b0e135a4b950e', 'DataTransfer base')
    for path, data in [(RUST, RUST_SOURCE), (IDL, IDL_SOURCE)]:
        f = root / path
        check(f.exists(), False, 'new interface path ' + path)
        f.write_bytes(data.encode('utf-8'))
    f = root / MOD
    f.write_bytes(replace_once(f.read_bytes(),
        'pub(crate) mod customevent;',
        'pub(crate) mod customevent;\npub(crate) mod dragevent;', 'register DragEvent module'))
    git(root, 'add', '--', MOD, RUST, IDL)
    git(root, 'diff', '--cached', '--check')
    check(set(git(root, 'diff', '--cached', '--name-only').splitlines()), before | {MOD, RUST, IDL}, 'alpha.9 stage 1 paths')
    check(git(root, 'diff', '--name-only'), '', 'alpha.9 stage 1 unstaged paths')
    print('PASS: DragEvent source staged; compilation and native routing not yet verified')

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('destination')
    main(parser.parse_args().destination)
