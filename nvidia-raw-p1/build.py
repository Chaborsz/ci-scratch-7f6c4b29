#!/usr/bin/env python3
"""Offline NVIDIA display-driver package auditor and P1 candidate builder."""
import argparse
import contextlib
import hashlib
import json
import mmap
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

VERSION = "P1"
CHUNK = 8 * 1024 * 1024
METADATA = {".inf", ".cat", ".nvi", ".xml", ".json"}
PE_SUFFIXES = {".dll", ".exe", ".sys", ".cpl", ".ocx", ".drv"}

def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()

def is_link(path):
    st = path.lstat()
    return path.is_symlink() or bool(getattr(st, "st_file_attributes", 0) & 0x400)

def files_under(root):
    result = []
    for base, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            p = Path(base) / name
            if is_link(p):
                raise ValueError(f"Links and reparse points are not supported: {p.name}")
        result.extend(Path(base) / name for name in files)
    return sorted(result, key=lambda p: p.relative_to(root).as_posix().casefold())

def decode_inf(path):
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")

def inf_entries(path):
    section = ""
    entries = []
    pending = ""
    for raw in decode_inf(path).splitlines():
        # INF comments start with a semicolon outside quoted strings.
        line = re.sub(r';(?=(?:[^"]*"[^"]*")*[^"]*$).*', '', raw).strip()
        line = pending + line
        if line.endswith("\\"):
            pending = line[:-1]
            continue
        pending = ""
        if not line:
            continue
        if line.startswith("[") and "]" in line:
            section = line[1:line.index("]")].strip()
        elif "=" in line:
            key, value = line.split("=", 1)
            entries.append((section, key.strip(), value.strip()))
    strings = {k.casefold(): v.strip().strip('"') for s,k,v in entries if s.casefold() == "strings"}
    def expand(s):
        for _ in range(4):
            t = re.sub(r"%([^%]+)%", lambda m: strings.get(m[1].casefold(), m[0]), s)
            if t == s:
                break
            s = t
        return s
    return [(s, expand(k), expand(v)) for s,k,v in entries]

def pe_imports(path):
    """Read PE import and delay-import names. Malformed/non-PE files yield an error."""
    with path.open("rb") as f:
        if os.fstat(f.fileno()).st_size < 64:
            return None
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as b:
            n = len(b)
            def u16(o): return struct.unpack_from("<H", b, o)[0]
            def u32(o): return struct.unpack_from("<I", b, o)[0]
            def u64(o): return struct.unpack_from("<Q", b, o)[0]
            def bounds(o, size):
                if o < 0 or o + size > n:
                    raise ValueError("PE offset out of bounds")
            if b[:2] != b"MZ":
                return None
            pe = u32(0x3c)
            bounds(pe, 24)
            if b[pe:pe+4] != b"PE\0\0":
                return None
            sections, optsize = u16(pe+6), u16(pe+20)
            opt = pe+24
            bounds(opt, optsize)
            magic = u16(opt)
            if magic == 0x10b:
                dirbase, countoff, imagebase = opt+96, opt+92, u32(opt+28)
            elif magic == 0x20b:
                dirbase, countoff, imagebase = opt+112, opt+108, u64(opt+24)
            else:
                raise ValueError("Unknown PE optional header")
            if countoff+4 > opt+optsize:
                raise ValueError("Truncated PE optional header")
            count = min(u32(countoff), (opt+optsize-dirbase)//8)
            hdrsize = u32(opt+60)
            stab = opt+optsize
            bounds(stab, sections*40)
            sec = [(u32(stab+i*40+12), u32(stab+i*40+16), u32(stab+i*40+20)) for i in range(sections)]
            def rva(r):
                if r < hdrsize:
                    bounds(r, 1)
                    return r
                for va, rawsize, raw in sec:
                    if va <= r < va+rawsize:
                        o = raw+r-va
                        bounds(o, 1)
                        return o
                raise ValueError("Unmapped PE RVA")
            def cstr(r):
                o = rva(r)
                end = b.find(b"\0", o, min(o+1024, n))
                if end < 0:
                    raise ValueError("Unterminated PE import")
                return b[o:end].decode("ascii", errors="replace")
            imports = []
            for idx, width in ((1,20),(13,32)):
                if idx >= count:
                    continue
                start, size = u32(dirbase+idx*8), u32(dirbase+idx*8+4)
                if not start or not size:
                    continue
                off = rva(start)
                for i in range(min(size//width, 8192)):
                    p = off+i*width
                    bounds(p, width)
                    row = b[p:p+width]
                    if not any(row):
                        break
                    name = u32(p+12) if idx == 1 else u32(p+4)
                    if idx == 13 and not (u32(p) & 1):
                        name -= imagebase
                    if name > 0:
                        imports.append({"kind": "import" if idx == 1 else "delay", "name": cstr(name)})
            return imports

def locate_core(root):
    if root.name.casefold() == "display.driver":
        return root
    found = []
    for base, dirs, _ in os.walk(root, followlinks=False):
        for name in dirs:
            p = Path(base) / name
            if is_link(p):
                raise ValueError("Source contains a link or reparse point")
            if name.casefold() == "display.driver":
                found.append(p)
    if len(found) != 1:
        raise ValueError(f"Expected exactly one Display.Driver directory, found {len(found)}")
    return found[0]

def verify_installer(exe, expected):
    digest = sha256(exe)
    if expected and digest.casefold() != expected.casefold():
        raise ValueError("Installer SHA-256 does not match the supplied value")
    if os.name != "nt":
        raise ValueError("Installer signature verification requires Windows; use an extracted directory here")
    env = os.environ.copy()
    env["NVIDIA_RAW_SOURCE_EXE"] = str(exe.resolve())
    cmd = ("$ErrorActionPreference='Stop'; "
           "$s=Get-AuthenticodeSignature -LiteralPath $env:NVIDIA_RAW_SOURCE_EXE; "
           "@{status=[string]$s.Status; subject=if($s.SignerCertificate){$s.SignerCertificate.Subject}else{''}} | ConvertTo-Json -Compress")
    p = subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",cmd],
                       capture_output=True,text=True,env=env,check=True)
    sig = json.loads(p.stdout)
    if sig.get("status") != "Valid" or "nvidia" not in sig.get("subject","").casefold():
        raise ValueError("Installer must have a valid NVIDIA Authenticode signature")
    return {"sha256":digest, "signature":sig}

def find_7zip(explicit):
    if explicit:
        return str(Path(explicit).resolve())
    found = shutil.which("7z") or shutil.which("7z.exe") or shutil.which("7zz")
    if found:
        return found
    p = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "7-Zip" / "7z.exe"
    if p.is_file():
        return str(p)
    raise ValueError("7-Zip not found; supply --sevenzip PATH")

def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")

def component_metadata(root, allfiles, core_set):
    records = []
    for p in allfiles:
        ext = p.suffix.casefold()
        if ext not in {".nvi", ".inf", ".cat"}:
            continue
        row = {"path":p.relative_to(root).as_posix(),"in_core":p.resolve() in core_set,
               "kind":ext[1:],"size":p.stat().st_size}
        if ext == ".nvi":
            try:
                if p.stat().st_size > 4 * 1024 * 1024:
                    raise ValueError("Manifest exceeds 4 MiB")
                data = p.read_bytes()
                declarations = data.replace(b"\0", b"").upper()
                if b"<!DOCTYPE" in declarations or b"<!ENTITY" in declarations:
                    raise ValueError("DTD and entity declarations are not parsed")
                doc = ET.fromstring(data)
                row["root_tag"] = doc.tag
                row["references"] = [
                    {"tag":e.tag,"attributes":dict(e.attrib),"text":(e.text or "").strip()[:256]}
                    for e in doc.iter()
                    if re.search(r"depend|component|service|package|prereq|require",e.tag,re.I)
                    or any(re.search(r"depend|component|service|package|prereq|require",k,re.I) for k in e.attrib)
                ][:2000]
            except (ValueError, ET.ParseError) as e:
                row["parse_note"] = str(e)
        elif ext == ".inf" and p.resolve() not in core_set:
            row["directives"] = [
                {"section":s,"key":k,"value":v} for s,k,v in inf_entries(p)
                if k.casefold() in {"driverver","addservice","servicebinary","include","needs","catalogfile","addcomponent"}
                or k.casefold().startswith("catalogfile.")
            ]
        records.append(row)
    return records

def audit(root, core, auditdir, source_info, expected_version):
    allfiles = files_under(root)
    corefiles = files_under(core)
    if not corefiles:
        raise ValueError("Display.Driver is empty")
    core_set = {p.resolve() for p in corefiles}
    names_all = {}
    for p in allfiles:
        names_all.setdefault(p.name.casefold(), []).append(p)
    core_names = {p.name.casefold() for p in corefiles}
    inventory = []
    with (auditdir / "source-inventory.jsonl").open("w",encoding="utf-8") as out:
        for p in allfiles:
            row = {"path":p.relative_to(root).as_posix(),"size":p.stat().st_size,"sha256":sha256(p)}
            inventory.append(row)
            out.write(json.dumps(row,ensure_ascii=False)+"\n")
    inf_report, pe_report, issues = [], [], []
    versions = set()
    for p in corefiles:
        rel = p.relative_to(core).as_posix()
        if p.suffix.casefold() == ".inf":
            entries = inf_entries(p)
            relevant, catalogs, sources = [], [], []
            for sec,key,val in entries:
                k, s = key.casefold(), sec.casefold()
                if k == "catalogfile" or k.startswith("catalogfile."):
                    cat = val.split(",")[0].strip().strip('"')
                    catalogs.append(cat)
                    if Path(cat).name.casefold() not in core_names:
                        issues.append({"inf":rel,"missing_catalog":cat})
                if s == "sourcedisksfiles" or s.startswith("sourcedisksfiles."):
                    name = key.strip().strip('"')
                    sources.append(name)
                    if "%" not in name and Path(name.replace("\\","/")).name.casefold() not in core_names:
                        issues.append({"inf":rel,"missing_source":name})
                if s == "version" and k == "driverver":
                    winver = val.rsplit(",", 1)[-1].strip()
                    match = re.fullmatch(r"\d+\.\d+\.(\d+)\.(\d{1,4})", winver)
                    if match:
                        number = (int(match[1]) % 10) * 10000 + int(match[2])
                        versions.add(f"{number//100}.{number%100:02d}")
                if (k in {"addservice","servicebinary","include","needs","copyfiles","addcomponent",
                          "addsoftware","coinstallers32","registerdlls","delservice","driverver"}
                    or k.startswith("addservice.")):
                    relevant.append({"section":sec,"key":key,"value":val})
            inf_report.append({"path":rel,"catalogs":catalogs,"source_entries":len(sources),
                               "directives":relevant})
        if p.suffix.casefold() in PE_SUFFIXES:
            try:
                imports = pe_imports(p)
                if imports is not None:
                    for item in imports:
                        name = item["name"].casefold()
                        item["in_core"] = name in core_names
                        item["elsewhere_in_source"] = name in names_all and name not in core_names
                    pe_report.append({"path":rel,"imports":imports})
            except (ValueError, struct.error, OverflowError) as e:
                pe_report.append({"path":rel,"parse_error":str(e)})
    cats = [p.relative_to(core).as_posix() for p in corefiles if p.suffix.casefold()==".cat"]
    hashes = {r["path"]:r["sha256"] for r in inventory}
    write_json(auditdir/"core-manifest.json", [{"path":p.relative_to(core).as_posix(),
               "sha256":hashes[p.relative_to(root).as_posix()]} for p in corefiles])
    if not inf_report or not cats:
        issues.append({"missing":"INF or CAT files in Display.Driver"})
    if expected_version not in versions:
        issues.append({"expected_driver_version":expected_version,"detected_versions":sorted(versions)})
    top = sorted({p.relative_to(root).parts[0] for p in allfiles},key=str.casefold)
    omitted = [] if root.resolve()==core.resolve() else [x for x in top if x.casefold() != core.relative_to(root).parts[0].casefold()]
    summary = {
        "builder_version":VERSION, "source":source_info,
        "source_files":len(allfiles), "core_files":len(corefiles),
        "core_bytes":sum(p.stat().st_size for p in corefiles),
        "source_top_level":top,"omitted_top_level":omitted,
        "inf_count":len(inf_report),"catalog_count":len(cats),
        "pe_count":len(pe_report),"detected_driver_versions":sorted(versions),"issues":issues,
        "candidate_install_allowed":not issues,
        "limitations":["Static imports do not establish runtime or dynamically loaded dependencies.",
                       "Catalog presence is not a Windows driver-signature verification.",
                       "All files inside Display.Driver are retained; resident services may remain.",
                       "No GPU, CUDA, display or installation tests were performed."]
    }
    write_json(auditdir/"summary.json",summary)
    write_json(auditdir/"inf-directives.json",inf_report)
    write_json(auditdir/"pe-imports.json",pe_report)
    write_json(auditdir/"catalogs.json",cats)
    write_json(auditdir/"source-components.json",component_metadata(root,allfiles,core_set))
    return summary, allfiles, inventory

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input",required=True,help="Official installer EXE or extracted directory")
    ap.add_argument("--output",required=True,help="New output directory")
    ap.add_argument("--sevenzip",help="Path to 7z executable for EXE extraction")
    ap.add_argument("--expected-sha256",help="Optional independently verified installer SHA-256")
    ap.add_argument("--expected-driver-version",default="617.42",help="Expected NVIDIA driver version")
    ap.add_argument("--zip",action="store_true",help="Also create a ZIP and SHA-256 sidecar")
    ap.add_argument("--audit-only",action="store_true",help="Write reports without copying driver files")
    a = ap.parse_args()
    inp, out = Path(a.input).resolve(), Path(a.output).resolve()
    if not inp.exists():
        ap.error("Input does not exist")
    zip_path = Path(str(out)+".zip")
    if out.exists() or (a.zip and (zip_path.exists() or Path(str(zip_path)+".sha256").exists())):
        ap.error("Output already exists; choose a new path")
    if inp.is_dir() and (out == inp or inp in out.parents):
        ap.error("Output must be outside the source directory")
    if a.expected_sha256 and not re.fullmatch(r"[0-9a-fA-F]{64}",a.expected_sha256):
        ap.error("Expected SHA-256 must be 64 hexadecimal characters")
    out.parent.mkdir(parents=True,exist_ok=True)
    with contextlib.ExitStack() as stack:
        source_info = {"kind":"extracted directory","signature":"not verified"}
        if inp.is_file():
            if inp.suffix.casefold() != ".exe":
                ap.error("Input file must be an EXE")
            source_info = {"kind":"installer",**verify_installer(inp,a.expected_sha256)}
            temp = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="nvidia-extract-")))
            subprocess.run([find_7zip(a.sevenzip),"x","-y",f"-o{temp}",str(inp)],check=True)
            root = temp
        else:
            if a.expected_sha256:
                ap.error("--expected-sha256 applies to installer EXE only")
            root = inp
        core = locate_core(root)
        stage = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix=".nvidia-raw-",dir=out.parent))) / "candidate"
        stage.mkdir()
        ad = stage/"Audit"
        ad.mkdir()
        summary, allfiles, inventory = audit(root,core,ad,source_info,a.expected_driver_version)
        if not a.audit_only and summary["candidate_install_allowed"]:
            shutil.copytree(core,stage/"Display.Driver")
            bypath = {r["path"]:r["sha256"] for r in inventory}
            for p in files_under(stage/"Display.Driver"):
                original = core / p.relative_to(stage/"Display.Driver")
                if sha256(p) != bypath[original.relative_to(root).as_posix()]:
                    raise ValueError("Copied driver file failed SHA-256 verification")
            here = Path(__file__).resolve().parent
            for name in ("Install-RAW-P1.ps1","Restore-RAW-P1.ps1","LOCAL-README.md"):
                shutil.copy2(here/name,stage/name)
        elif not a.audit_only:
            (stage/"BUILD-BLOCKED.txt").write_text("Review Audit/summary.json. No driver files copied.\n",encoding="utf-8")
        os.replace(stage,out)
    if a.zip and not a.audit_only and summary["candidate_install_allowed"]:
        zpath = zip_path
        tmp = Path(str(zpath)+".partial")
        try:
            with zipfile.ZipFile(tmp,"w",zipfile.ZIP_DEFLATED,compresslevel=1,allowZip64=True) as z:
                for p in files_under(out):
                    z.write(p,(Path(out.name)/p.relative_to(out)).as_posix())
            os.replace(tmp,zpath)
        finally:
            if tmp.exists():
                tmp.unlink()
        Path(str(zpath)+".sha256").write_text(f"{sha256(zpath)}  {zpath.name}\n",encoding="ascii")
    print(json.dumps({"output":str(out),"candidate_install_allowed":summary["candidate_install_allowed"],
                      "issues":len(summary["issues"]),"core_files":summary["core_files"]}))
    return 0 if summary["candidate_install_allowed"] else 2

if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError,OSError,subprocess.SubprocessError) as e:
        print(f"ERROR: {e}",file=sys.stderr)
        sys.exit(1)
