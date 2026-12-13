#!/usr/bin/env python3
"""Alpha.5 R1: opt-in dedicated ChatGPT shell, preserving alpha.4 R3 motor."""
import argparse
from pathlib import Path
from prepare import git, check, PATCHES
from prepare_r2 import replace_once
from prepare_alpha4_r3 import main as prepare_alpha4_r3

GUI = 'ports/servoshell/desktop/gui.rs'
HEADED = 'ports/servoshell/desktop/headed_window.rs'
BASE_BLOBS = {
    GUI: 'a8a5a481cf8a693f963680eb353f50cd521ad203',
    HEADED: '336506242b25da56d9ec683a206f238e61fb469f',
}

def main(destination):
    prepare_alpha4_r3(destination)
    root = Path(destination).resolve()
    check(git(root, 'hash-object', PATCHES[0][2]), 'd9c2627b6dfa6bcb0048865173aca0d692034b00', 'alpha.4 R3 exact SVG source')
    check(git(root, 'hash-object', PATCHES[1][2]), PATCHES[1][4], 'alpha.4 R3 exact rasterizer source')
    for path, sha in BASE_BLOBS.items():
        check(git(root, 'hash-object', path), sha, 'unchanged shell base '+path)
    f = root / GUI
    data = f.read_bytes()
    data = replace_once(data,
        '    /// The height of the top toolbar of this user inteface ie the distance from the top of the',
        '''    /// Hide ordinary browser chrome only in explicit app mode, only after the
    /// single active webview has completed loading the exact HTTPS ChatGPT origin.
    /// Other origins and multi-tab windows retain normal navigation controls.
    pub(crate) fn is_chatgpt_app_view(window: &ServoShellWindow) -> bool {
        static APP_MODE: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
        if !*APP_MODE.get_or_init(|| std::env::var("CGP_APP_MODE").as_deref() == Ok("1")) ||
            window.webviews().len() != 1
        {
            return false;
        }
        window.active_webview().is_some_and(|webview| {
            webview.load_status() == LoadStatus::Complete &&
                webview.url().is_some_and(|url| {
                    url.scheme() == "https" &&
                        url.host_str() == Some("chatgpt.com") &&
                        url.port_or_known_default() == Some(443) &&
                        url.username().is_empty() &&
                        url.password().is_none()
                })
        })
    }

    /// The height of the top toolbar of this user inteface ie the distance from the top of the''', 'trusted single-origin shell predicate')
    data = replace_once(data,
        '            if !headed_window.is_fullscreen_from_document() {',
        '''            if !headed_window.is_fullscreen_from_document() &&
                !Gui::is_chatgpt_app_view(window)
            {''', 'hide toolbar only for dedicated ChatGPT view')
    f.write_bytes(data)
    f = root / HEADED
    data = f.read_bytes()
    data = replace_once(data,
        '        let title = window\n            .active_webview()',
        '''        let title = if Gui::is_chatgpt_app_view(window) {
            "ChatGPT Portable - chatgpt.com".to_owned()
        } else {
            window
            .active_webview()''', 'fixed native title for dedicated view')
    data = replace_once(data,
        '            .unwrap_or_else(|| INITIAL_WINDOW_TITLE.to_string());\n        if title !=',
        '''            .unwrap_or_else(|| INITIAL_WINDOW_TITLE.to_string())
        };
        if title !=''', 'close dedicated title expression')
    f.write_bytes(data)
    git(root, 'add', '--', GUI, HEADED)
    git(root, 'diff', '--cached', '--check')
    check(set(git(root, 'diff', '--cached', '--name-only').splitlines()), {p[2] for p in PATCHES} | {GUI, HEADED}, 'alpha.5 staged paths')
    check(git(root, 'diff', '--name-only'), '', 'alpha.5 unstaged paths')
    for path in (GUI, HEADED):
        print('PASS: shell staged blob:', path, git(root, 'rev-parse', ':' + path))

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('destination')
    main(parser.parse_args().destination)
