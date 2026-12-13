#!/usr/bin/env python3
"""Alpha.4 R3: normalize href precedence on the exact compiled R2 source."""
import argparse
from pathlib import Path
from prepare import git, check, PATCHES
from prepare_r2 import replace_once
from prepare_alpha4 import main as prepare_alpha4

def main(destination):
    prepare_alpha4(destination)
    root = Path(destination).resolve()
    path = PATCHES[0][2]
    f = root / path
    check(git(root, 'hash-object', path), '3136baf13e4881de1028c5acff36d5066ab33573', 'alpha.4 R2 exact source')
    data = f.read_bytes()
    data = replace_once(data,
        '''        let Some(href) = use_element.GetAttributeNS(None, "href".into()).or_else(|| {
            use_element.GetAttributeNS(
                Some("http://www.w3.org/1999/xlink".into()), "href".into(),
            )
        }) else {
            return;
        };''',
        '''        let modern_href = use_element.GetAttributeNS(None, "href".into());
        let has_modern_href = modern_href.is_some();
        // The rasterizer must not see a competing legacy attribute when modern
        // href is present, including an empty or non-fragment modern href.
        if has_modern_href {
            use_element.RemoveAttributeNS(
                cx, Some("http://www.w3.org/1999/xlink".into()), "href".into(),
            );
        }
        let Some(href) = modern_href.or_else(|| {
            use_element.GetAttributeNS(
                Some("http://www.w3.org/1999/xlink".into()), "href".into(),
            )
        }) else {
            return;
        };''', 'normalize precedence on serialization clone')
    data = replace_once(data,
        '        set_svg_attribute(cx, use_element, "href", &href.str());',
        '''        if !has_modern_href {
            // Legacy-only local reference: normalize to exactly one attribute.
            // Non-fragment legacy URLs retain the existing handling above.
            use_element.RemoveAttributeNS(
                cx, Some("http://www.w3.org/1999/xlink".into()), "href".into(),
            );
            set_svg_attribute(cx, use_element, "href", &href.str());
        }''', 'remove competing legacy local reference')
    f.write_bytes(data)
    git(root, 'add', '--', path)
    git(root, 'diff', '--cached', '--check')
    check(set(git(root, 'diff', '--cached', '--name-only').splitlines()), {p[2] for p in PATCHES}, 'R3 staged paths')
    check(git(root, 'diff', '--name-only'), '', 'R3 unstaged paths')
    print('PASS: alpha.4 R3 staged source blob:', git(root, 'rev-parse', f':{path}'))

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('destination')
    main(parser.parse_args().destination)
