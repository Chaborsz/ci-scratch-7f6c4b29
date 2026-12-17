#!/usr/bin/env python3
"""COM probe R3: exactly one change to stock Winit 0.30.13, no legacy style."""
import hashlib
import io
from pathlib import Path
import tarfile
import urllib.request

root = Path.cwd()
vendor = root / "vendor-cgp"
vendor.mkdir(exist_ok=True)
archive = urllib.request.urlopen(
    "https://static.crates.io/crates/winit/winit-0.30.13.crate", timeout=90).read()
assert hashlib.sha256(archive).hexdigest() == "a6755fa58a9f8350bd1e472d4c3fcc25f824ec358933bba33306d0b63df5978d"
with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
    tar.extractall(vendor, filter="data")
p = vendor / "winit-0.30.13/src/platform_impl/windows/window_state.rs"
s = p.read_text(encoding="utf-8")
old = "        let mut style_ex = WS_EX_WINDOWEDGE | WS_EX_ACCEPTFILES;"
assert s.count(old) == 1
p.write_text(s.replace(old, "        let mut style_ex = WS_EX_WINDOWEDGE;"), encoding="utf-8")
print("PASS: checksum-pinned Winit with only legacy window style removed")
