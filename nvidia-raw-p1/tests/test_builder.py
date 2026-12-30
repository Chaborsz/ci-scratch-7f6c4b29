import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("rawbuild",ROOT/"build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

def fake_pe():
    b = bytearray(0x800)
    def w16(o,v): struct.pack_into("<H",b,o,v)
    def w32(o,v): struct.pack_into("<I",b,o,v)
    b[:2]=b"MZ"; w32(0x3c,0x80)
    b[0x80:0x84]=b"PE\0\0"
    w16(0x86,1); w16(0x94,0xf0)
    opt=0x98
    w16(opt,0x20b); w32(opt+60,0x200); w32(opt+108,16)
    w32(opt+112+8,0x1100); w32(opt+112+12,40)
    w32(opt+112+13*8,0x1200); w32(opt+112+13*8+4,64)
    sec=opt+0xf0
    w32(sec+12,0x1000); w32(sec+16,0x600); w32(sec+20,0x200)
    w32(0x300+12,0x1180); b[0x380:0x38d]=b"kernel32.dll\0"
    w32(0x400,1); w32(0x404,0x1280); b[0x480:0x48c]=b"nvtest.dll\0\0"
    return b

class BuilderTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.src=self.base/"source"; self.core=self.src/"Display.Driver"
        self.core.mkdir(parents=True)
        (self.src/"Optional.App").mkdir()
        (self.src/"Optional.App"/"app.txt").write_text("optional")
        (self.src/"Optional.App"/"component.nvi").write_text(
            '<Component name="Optional"><Dependency name="Display.Driver"/></Component>')
        (self.core/"display.inf").write_text("[Version]\nCatalogFile.NTamd64=display.cat\nDriverVer=01/01/2026,32.0.16.1742\n[SourceDisksFiles]\ncore.dll=1\n[Install]\nAddService=Example,0,Service\n[Service]\nServiceBinary=%12%\\core.dll\n",encoding="utf-8")
        (self.core/"display.cat").write_bytes(b"test catalog")
        (self.core/"core.dll").write_bytes(fake_pe())
    def run_build(self,*args):
        return subprocess.run([sys.executable,str(ROOT/"build.py"),"--input",str(self.src),
                               "--output",str(self.base/"P1_617.42"),*args],capture_output=True,text=True)
    def test_pe_imports(self):
        imports=build.pe_imports(self.core/"core.dll")
        self.assertEqual([(i["kind"],i["name"]) for i in imports],
                         [("import","kernel32.dll"),("delay","nvtest.dll")])
    def test_build_and_zip(self):
        p=self.run_build("--zip")
        self.assertEqual(p.returncode,0,p.stderr)
        out=self.base/"P1_617.42"
        self.assertEqual((out/"Display.Driver"/"core.dll").read_bytes(),fake_pe())
        self.assertFalse((out/"Optional.App").exists())
        report=json.loads((out/"Audit"/"summary.json").read_text())
        self.assertTrue(report["candidate_install_allowed"])
        self.assertIn("Optional.App",report["omitted_top_level"])
        components=json.loads((out/"Audit"/"source-components.json").read_text())
        self.assertTrue(any(x["kind"]=="nvi" and not x["in_core"] and x.get("references")
                            for x in components))
        z=Path(str(out)+".zip")
        self.assertTrue(zipfile.is_zipfile(z))
        self.assertEqual(Path(str(z)+".sha256").read_text().split()[0],hashlib.sha256(z.read_bytes()).hexdigest())
        self.assertNotEqual(self.run_build().returncode,0)
    def test_missing_catalog_blocks(self):
        (self.core/"display.cat").unlink()
        p=self.run_build()
        self.assertEqual(p.returncode,2,p.stderr)
        out=self.base/"P1_617.42"
        self.assertTrue((out/"BUILD-BLOCKED.txt").exists())
        self.assertFalse((out/"Display.Driver").exists())
    def test_missing_source_blocks(self):
        (self.core/"core.dll").unlink()
        self.assertEqual(self.run_build().returncode,2)
    def test_audit_only(self):
        p=self.run_build("--audit-only")
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertFalse((self.base/"P1_617.42"/"Display.Driver").exists())
    def test_wrong_version_blocks(self):
        p=self.run_build("--expected-driver-version","999.99")
        self.assertEqual(p.returncode,2,p.stderr)
        self.assertFalse((self.base/"P1_617.42"/"Display.Driver").exists())
    @unittest.skipUnless(os.name == "nt" and shutil.which("pwsh"), "Windows PowerShell test")
    def test_windows_dry_run_and_tamper(self):
        p=self.run_build()
        self.assertEqual(p.returncode,0,p.stderr)
        out=self.base/"P1_617.42"
        cmd=["pwsh","-NoProfile","-NonInteractive","-File",str(out/"Install-RAW-P1.ps1")]
        check=subprocess.run(cmd,capture_output=True,text=True)
        self.assertEqual(check.returncode,0,check.stderr)
        self.assertIn("No system changes",check.stdout)
        (out/"Display.Driver"/"core.dll").write_bytes(b"changed")
        self.assertNotEqual(subprocess.run(cmd,capture_output=True).returncode,0)
    def test_output_inside_source_rejected(self):
        p=subprocess.run([sys.executable,str(ROOT/"build.py"),"--input",str(self.src),
                          "--output",str(self.src/"out")],capture_output=True)
        self.assertNotEqual(p.returncode,0)
    def test_links_rejected(self):
        try:
            (self.core/"link").symlink_to(self.core/"core.dll")
        except OSError:
            self.skipTest("Symlinks unavailable")
        self.assertNotEqual(self.run_build().returncode,0)

if __name__ == "__main__":
    unittest.main()
