#!/usr/bin/env python3
"""R2: preserve SVG use-instance color inheritance on the validated R1 source."""
import argparse
from pathlib import Path
from prepare import prepare, git, check, PATCHES

def replace_once(data, old, new, label):
    old, new = old.encode(), new.encode()
    check(data.count(old), 1, label)
    return data.replace(old, new, 1)

def main(destination):
    prepare(destination)
    root = Path(destination).resolve()
    path = PATCHES[0][2]
    f = root / path
    check(git(root, 'hash-object', path), '95d3b45e6eb3ad87041dca99e232f36fd9458607', 'R1 exact source')
    data = f.read_bytes()
    data = replace_once(data,
        '        let svg = style.get_inherited_svg();',
        '''        // The isolated SVG image cannot inherit color from its HTML host.
        // Carry that color into the rasterizer, including onto use instances.
        let (color, _) = absolute_color_hex(&current_color);
        set_svg_attribute(cx, cloned_element, "color", &color);
        let svg = style.get_inherited_svg();''', 'serialize inherited color')
    data = replace_once(data,
        '        let Some(style) = source_element.style_without_reflow() else {',
        '''        // Keep definition attributes in their original form. Computed paint from
        // the definition's document position is not the paint of a use instance.
        if source_node
            .inclusive_ancestors_unrooted(cx.no_gc(), ShadowIncluding::No)
            .any(|ancestor| {
                ancestor.downcast::<Element>().is_some_and(|element| {
                    matches!(element.local_name(), &local_name!("defs") | &local_name!("symbol"))
                })
            })
        {
            continue;
        }
        let Some(style) = source_element.style_without_reflow() else {''', 'preserve internal definitions')
    data = replace_once(data,
        '        inline_svg_paint_attributes(cx, referenced_node, &cloned_node);\n        let _ = root_node.AppendChild(cx, &cloned_node);',
        '''        // A referenced subtree must inherit its paint at the use instance, not
        // at the original (often hidden) sprite. Store it as a definition so
        // a referenced group is not also painted independently at its origin.
        let options = StringOrElementCreationOptions::ElementCreationOptions(
            ElementCreationOptions { is: None },
        );
        if let Ok(defs) = document.CreateElementNS(
            cx, Some("http://www.w3.org/2000/svg".into()), "defs".into(), options,
        ) {
            let defs_node = defs.upcast::<Node>();
            if defs_node.AppendChild(cx, &cloned_node).is_ok() {
                let _ = root_node.AppendChild(cx, defs_node);
            }
        }''', 'preserve external reference context')
    data = replace_once(data,
        'use crate::dom::bindings::codegen::Bindings::DocumentBinding::DocumentMethods;',
        '''use crate::dom::bindings::codegen::Bindings::DocumentBinding::{
    DocumentMethods, ElementCreationOptions,
};
use crate::dom::bindings::codegen::UnionTypes::StringOrElementCreationOptions;''', 'document API imports')
    f.write_bytes(data)
    git(root, 'add', '--', path)
    git(root, 'diff', '--cached', '--check')
    check(set(git(root, 'diff', '--cached', '--name-only').splitlines()), {p[2] for p in PATCHES}, 'R2 staged paths')
    check(git(root, 'diff', '--name-only'), '', 'R2 unstaged paths')
    print('PASS: R2 staged source blob:', git(root, 'rev-parse', f':{path}'))

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('destination')
    main(parser.parse_args().destination)
