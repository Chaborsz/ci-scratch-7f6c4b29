#!/usr/bin/env python3
"""Alpha.4 R2: normalize same-document legacy xlink references in SVG clones."""
import argparse
from pathlib import Path
from prepare import git, check, PATCHES
from prepare_r2 import main as prepare_r2, replace_once

def main(destination):
    prepare_r2(destination)
    root = Path(destination).resolve()
    path = PATCHES[0][2]
    f = root / path
    check(git(root, 'hash-object', path), 'efc6f91ad974d59f3f577eef35a88fec9d461535', 'R2 exact source')
    data = f.read_bytes()
    data = replace_once(data,
        'use crate::dom::bindings::codegen::Bindings::NodeBinding::NodeMethods;',
        '''use crate::dom::bindings::codegen::Bindings::ElementBinding::ElementMethods;
use crate::dom::bindings::codegen::Bindings::NodeBinding::NodeMethods;''', 'ElementMethods import')
    data = replace_once(data,
        '''        let href = use_element.get_string_attribute(&local_name!("href"));
        let Some(id_string) = href.str().strip_prefix("#").map(DOMString::from) else {
            return;
        };''',
        '''        // SVG 2: unnamespaced href takes precedence, even if empty.
        // Legacy xlink:href remains valid when href is absent.
        let Some(href) = use_element.GetAttributeNS(None, "href".into()).or_else(|| {
            use_element.GetAttributeNS(
                Some("http://www.w3.org/1999/xlink".into()), "href".into(),
            )
        }) else {
            return;
        };
        let Some(id_string) = href.str().strip_prefix("#").map(DOMString::from) else {
            return;
        };
        // Only normalize local fragments, on the serialization clone.
        // This lets the rasterizer consume an ordinary SVG href.
        set_svg_attribute(cx, use_element, "href", &href.str());''', 'namespace-aware local href')
    f.write_bytes(data)
    git(root, 'add', '--', path)
    git(root, 'diff', '--cached', '--check')
    check(set(git(root, 'diff', '--cached', '--name-only').splitlines()), {p[2] for p in PATCHES}, 'alpha.4 staged paths')
    check(git(root, 'diff', '--name-only'), '', 'alpha.4 unstaged paths')
    print('PASS: alpha.4 staged source blob:', git(root, 'rev-parse', f':{path}'))

if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('destination')
    main(parser.parse_args().destination)
