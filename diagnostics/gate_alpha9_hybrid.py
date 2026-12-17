"""Real Explorer -> hybrid receiver; require one native drop and classify transport."""
import functools
import http.server
import json
import os
import pathlib
import subprocess
import threading
import time
import urllib.request

root = pathlib.Path.cwd()
out = root / "alpha9-hybrid-results"
out.mkdir(exist_ok=True)
engine, = (root / "r2").rglob("servoshell.exe")
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0),
    functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root / "diagnostics")))
threading.Thread(target=server.serve_forever, daemon=True).start()
port = 17926
def req(method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
        method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=20) as result:
        return json.loads(result.read())["value"]

session = None
proc = None
report = {"constructor": None, "native_windows_drop": "NOT_TESTED"}
with (out / "servo.log").open("wb") as log:
    try:
        profile = out / "profile"
        profile.mkdir(exist_ok=True)
        trace = out / "native-drop.trace"
        trace.unlink(missing_ok=True)
        proc = subprocess.Popen([str(engine), "--hard-fail",
            "--window-size", "720x520", "--config-dir", str(profile),
            f"--webdriver={port}", "about:blank"], cwd=engine.parent,
            stdout=log, stderr=subprocess.STDOUT,
            env=dict(os.environ, CGP_NATIVE_DROP_TRACE=str(trace.resolve()), CGP_NATIVE_DROP_MODE="hybrid"))
        for _ in range(60):
            if proc.poll() is not None:
                raise RuntimeError(f"Servo exited: {proc.returncode}")
            try:
                req("GET", "/status")
                break
            except Exception:
                time.sleep(.5)
        else:
            raise RuntimeError("WebDriver readiness timeout")
        session = req("POST", "/session", {"capabilities":{"alwaysMatch":{},"firstMatch":[{}]}})["sessionId"]
        prefix = "/session/" + session
        req("POST", prefix + "/url", {"url":f"http://127.0.0.1:{server.server_port}/alpha9_drag_fixture.html"})
        for _ in range(40):
            result = req("POST", prefix + "/execute/sync", {"script":"return window.report || null","args":[]})
            if result and result.get("constructor") is not None:
                report["constructor"] = result["constructor"]
                break
            time.sleep(.25)
        if not report["constructor"] or not report["constructor"].get("pass"):
            raise RuntimeError(f"DragEvent constructor regression: {report}")
        files = {"alpha9-explorer-fixture.bin": bytes([0,1,2,255,128])}
        source = out / "source"
        source.mkdir(exist_ok=True)
        for name, data in files.items():
            (source / name).write_bytes(data)
        cmd = ["powershell.exe", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass",
            "-File", str(root / "diagnostics" / "alpha9_explorer_drag.ps1"),
            "-TargetPid", str(proc.pid), "-File1", str(source / "alpha9-explorer-fixture.bin")]
        try:
            drag = subprocess.run(cmd, capture_output=True, text=True, timeout=100)
            (out / "ole.log").write_text(drag.stdout + "\n" + drag.stderr, encoding="utf-8")
            if drag.returncode:
                raise RuntimeError(f"Explorer automation failed ({drag.returncode}): {drag.stderr.strip()}")
            for _ in range(60):
                result = req("POST", prefix + "/execute/sync", {
                    "script": "return window.report || null", "args": []})
                report["dom"] = result
                if result and (result.get("files") or result.get("error")):
                    break
                time.sleep(.25)
            time.sleep(.8)
            result = req("POST", prefix + "/execute/sync", {"script":"return window.report || null","args":[]})
            report["dom"] = result
            events = result["events"]
            drops = [e for e in events if e["type"] == "drop"]
            hover = [e for e in events if e["type"] == "dragover"]
            enters = [e for e in events if e["type"] == "dragenter"]
            if len(drops) != 1 or not hover or not enters:
                raise RuntimeError("Expected enter/over and exactly one grouped drop")
            if not all(e["trusted"] and e["dragEvent"] and e["mouseEvent"] for e in events):
                raise RuntimeError("Expected trusted native DragEvent")
            if not all(e["fileCount"] == 0 for e in hover + enters):
                raise RuntimeError("File bytes exposed during protected hover")
            if not any(e["itemCount"] == 1 and "Files" in e["types"] and
                       drops[0]["at"] >= e["at"] for e in hover):
                raise RuntimeError("No protected native drag negotiation")
            if drops[0]["fileCount"] != 1 or drops[0]["itemCount"] != 1:
                raise RuntimeError("Files not grouped in native drop")
            got = {f["name"]: bytes(f["bytes"]) for f in result["files"]}
            if got != files or result.get("error"):
                raise RuntimeError("Native dropped file bytes mismatch")
            trace_text = trace.read_text(encoding="utf-8")
            for stage in ("ole.legacy_register enabled=1 hybrid=true", "ole.late_deferred", "ole.late_register hresult=0x00000000", "shell.forward", "dom.drop"):
                if stage not in trace_text:
                    raise RuntimeError(f"Missing native trace: {stage}")
            legacy = trace_text.count("ole.legacy_drop ")
            ole = trace_text.count("ole.drop callback=1")
            if legacy + ole != 1:
                raise RuntimeError(f"Ambiguous native transport: legacy={legacy} ole={ole}")
            if trace_text.count("shell.forward ") != 1 or trace_text.count("dom.drop ") != 1:
                raise RuntimeError("Duplicate hybrid drop")
            report["transport"] = "legacy" if legacy else "ole"
            if ole and not any(e["itemCount"] == 1 and drops[0]["at"] - e["at"] >= 200 for e in hover):
                raise RuntimeError("Hybrid OLE did not deliver pre-release hover")
            if legacy and "shell.drop_source legacy=true" not in trace_text:
                raise RuntimeError("Legacy release position not used")
            if "alpha9-explorer-fixture" in trace_text:
                raise RuntimeError("Trace disclosed fixture name")
            report["native_windows_drop"] = "PASS"
            print("PASS: actual Explorer hybrid receiver, exactly one native drop and byte-exact delivery", flush=True)
        except Exception:
            report["native_windows_drop"] = "FAIL"
            try:
                report["dom"] = req("POST", prefix + "/execute/sync", {
                    "script": "return window.report || null", "args": []})
            except Exception:
                pass
            raise
    finally:
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        if session:
            try:
                req("DELETE", "/session/" + session)
            except Exception:
                pass
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        server.shutdown()
        server.server_close()
