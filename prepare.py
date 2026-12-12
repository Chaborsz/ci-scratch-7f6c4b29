#!/usr/bin/env python3
"""Prepare exactly Servo v0.9.0 + two pinned, reviewed upstream PR file changes."""
import argparse
import pathlib
import subprocess

BASE = 'd3c09dcb1e33f1106af961a2bb2e9db953b1edf8'
REMOTE = 'https://github.com/servo/servo.git'
PATCHES = (
    (50733, '0f6d2e01a9951454fa62cce816612a92c1a8327d',
     'components/script/dom/svg/svgsvgelement.rs',
     '6a98c85e429c3b7e32ad22541ae356608beb7c31', '936db26a279f7531b1e390efcaf5dd41b2c6b3af'),
    (50727, 'd56fc1d0161b3690d1a88e0a31d7432846193bf0',
     'components/net/image_cache.rs',
     '825fd21e7c09556f476d044a6316000eef0c3de9', '72981309ff1698998b26f994d5b97cf89d5d68f1'),
)

def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True).strip()

def check(actual, expected, label):
    if actual != expected:
        raise RuntimeError(f'{label}: expected {expected!r}, got {actual!r}')

def prepare(root):
    root = pathlib.Path(root).resolve()
    if root.exists():
        raise RuntimeError('Destination already exists; use a new directory. Existing files are not modified.')
    root.mkdir(parents=True)
    git(root, 'init')
    git(root, 'config', 'core.autocrlf', 'false')
    git(root, 'remote', 'add', 'origin', REMOTE)
    git(root, 'fetch', '--no-tags', '--depth=1', 'origin', 'refs/tags/v0.9.0')
    check(git(root, 'rev-parse', 'FETCH_HEAD'), BASE, 'base revision')
    git(root, 'checkout', '--detach', BASE)
    for number, commit, path, before, after in PATCHES:
        check(git(root, 'rev-parse', f'HEAD:{path}'), before, f'PR {number} base blob')
        try:
            git(root, 'fetch', '--no-tags', '--depth=2', 'origin', commit)
        except subprocess.CalledProcessError:
            git(root, 'fetch', '--no-tags', '--depth=2', 'origin', f'refs/pull/{number}/head')
        check(git(root, 'rev-parse', 'FETCH_HEAD'), commit, f'PR {number} revision')
        check(git(root, 'rev-parse', f'{commit}^'), BASE, f'PR {number} parent')
        check(git(root, 'diff-tree', '--no-commit-id', '--name-only', '-r', commit), path, f'PR {number} changed files')
        check(git(root, 'rev-parse', f'{commit}:{path}'), after, f'PR {number} target blob')
        git(root, 'checkout', commit, '--', path)
        check(git(root, 'rev-parse', f':{path}'), after, f'PR {number} staged blob')
    check(set(git(root, 'diff', '--cached', '--name-only').splitlines()), {p[2] for p in PATCHES}, 'staged paths')
    git(root, 'diff', '--cached', '--check')
    check(git(root, 'diff', '--name-only'), '', 'unstaged paths')
    print('PASS: exact base and both reviewed blobs; only two expected files changed.')
    print(root)

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('destination')
    prepare(parser.parse_args().destination)
