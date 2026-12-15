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

    # Alpha.7 R1: keep intentional transparent selection on system blur.
    # Ordinary nontransparent inactive selections retain the original grey.
    layout = 'components/layout/display_list/mod.rs'
    check(git(root, 'hash-object', layout), '2a4a536150ba3dfe6221ddfdba81b0fc8437e019', 'exact base display list')
    f = root / layout
    data = replace_once(f.read_bytes(),
        '''            let selection_color = if builder.frame_focused {
                selected_style
                    .get_background_color()
                    .as_absolute()
                    .unwrap_or(&unfocused_color)
            } else {
                &unfocused_color
            };''',
        '''            let selection_background = selected_style.get_background_color().as_absolute();
            // Preserve CSS-suppressed selection (e.g. an empty editor placeholder)
            // even when a native modal dialog removes system focus.
            let selection_color = if builder.frame_focused ||
                selection_background.is_some_and(|color| color.is_transparent())
            {
                selection_background.unwrap_or(&unfocused_color)
            } else {
                &unfocused_color
            };''', 'respect transparent selection without focus')
    f.write_bytes(data)
    git(root, 'add', '--', layout)
    git(root, 'diff', '--cached', '--check')
    check(set(git(root, 'diff', '--cached', '--name-only').splitlines()), {p[2] for p in PATCHES} | {GUI, HEADED, layout}, 'alpha.7 R1 staged paths')
    check(git(root, 'diff', '--name-only'), '', 'alpha.7 R1 unstaged paths')
    print('PASS: unfocused selection patch blob:', git(root, 'rev-parse', ':' + layout))


    # Alpha.8: every streamed network body needs a reader, including a
    # disk-backed File/Blob (BodySource::Object). In-memory bodies bypass it.
    body = 'components/script/fetch/body.rs'
    check(git(root, 'hash-object', body), 'b2ed346e34304ac66a1a1d5ff9901a6dfcad7673', 'exact fetch body source')
    f = root / body
    data = replace_once(f.read_bytes(),
        '''        // If we're using an actual ReadableStream, acquire a reader for it.
        if let SendableBody::Stream {
            source: BodySource::Null,
            stream,
            task_source,
        } = &self.body''',
        '''        // Every streamed body needs a reader, not only a null-source body.
        // Disk-backed Blob/File bodies also use the streamed IPC path.
        if let SendableBody::Stream {
            stream,
            task_source,
            ..
        } = &self.body''', 'acquire reader for file-backed body')
    f.write_bytes(data)
    git(root, 'add', '--', body)
    git(root, 'diff', '--cached', '--check')
    check(set(git(root, 'diff', '--cached', '--name-only').splitlines()), {p[2] for p in PATCHES} | {GUI, HEADED, layout, body}, 'alpha.8 staged paths')
    check(git(root, 'diff', '--name-only'), '', 'alpha.8 unstaged paths')
    print('PASS: file body reader patch blob:', git(root, 'rev-parse', ':' + body))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('destination')
    main(parser.parse_args().destination)
