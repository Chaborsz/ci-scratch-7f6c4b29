#!/usr/bin/env python3
"""Package only our source files. Never include a driver or build output."""
from pathlib import Path
import hashlib
import sys
import zipfile
root=Path(__file__).resolve().parent
out=Path(sys.argv[1] if len(sys.argv)>1 else "NVIDIA_RAW_P1_Builder.zip").resolve()
names=["build.py","package.py","Install-RAW-P1.ps1","Restore-RAW-P1.ps1","LOCAL-README.md","tests/test_builder.py"]
with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    for name in names:
        info=zipfile.ZipInfo("NVIDIA_RAW_P1_Builder/"+name,(2026,1,1,0,0,0))
        info.compress_type=zipfile.ZIP_DEFLATED
        info.external_attr=0o100644 << 16
        z.writestr(info,(root/name).read_bytes())
h=hashlib.sha256(out.read_bytes()).hexdigest()
Path(str(out)+".sha256").write_text(h+"  "+out.name+"\n",encoding="ascii")
print(h,out.name)
