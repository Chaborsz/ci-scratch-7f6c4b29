"""Real Explorer -> native DOM hover and painted indicator before mouse release."""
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
out = root / "alpha9-visual-hover-results"
out.mkdir(exist_ok=True)
engine, = (root / "r2").rglob("servoshell.exe")
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0),
    functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root / "diagnostics")))
threading.Thread(target=server.serve_forever, daemon=True).start()
port = 17927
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
            env=dict(os.environ, CGP_NATIVE_DROP_TRACE=str(trace.resolve()), CGP_NATIVE_DROP_MODE="ole-visible"))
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
        req("POST", prefix + "/url", {"url":f"http://127.0.0.1:{server.server_port}/alpha9_visual_hover_fixture.html"})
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
            "-TargetPid", str(proc.pid), "-File1", str(source / "alpha9-explorer-fixture.bin"), "-VerifyHoverPixel"]
        try:
            drag = subprocess.run(cmd, capture_output=True, text=True, timeout=100)
            (out / "ole.log").write_text(drag.stdout + "\n" + drag.stderr, encoding="utf-8")
            if drag.returncode:
                raise RuntimeError(f"Explorer automation failed ({drag.returncode}): {drag.stderr.strip()}")
            if "PASS: hover indicator visible on screen before mouse release" not in drag.stdout:
                raise RuntimeError("Painted hover gate missing")
            for _ in range(60):
                result = req("POST", prefix + "/execute/sync", {
                    "script": "return window.report || null", "args": []})
                report["dom"] = result
                if result and (result.get("files") or result.get("error")):
                    break
                time.sleep(.25)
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
                       drops[0]["at"] - e["at"] >= 200 for e in hover):
                raise RuntimeError("No protected Explorer hover sufficiently before release")
            if drops[0]["fileCount"] != 1 or drops[0]["itemCount"] != 1:
                raise RuntimeError("Files not grouped in native drop")
            got = {f["name"]: bytes(f["bytes"]) for f in result["files"]}
            if got != files or result.get("error"):
                raise RuntimeError("Native dropped file bytes mismatch")
            trace_text = trace.read_text(encoding="utf-8")
            for stage in ("shell.ready r14=1", "visible=true", "ole.visible_deferred", "ole.visible_register", "shell.visible shown=true", "ole.receiver_style acceptfiles=false", "ole.enter_style acceptfiles=false", "ole.enter", "ole.get_data", "ole.files", "ole.over", "shell.hover_tick active_view=true native=true", "shell.hover_forward phase=Hover", "dom.route phase=Hover target=true", "dom.enter phase=Hover", "ole.drop", "ole.drop_result", "shell.forward", "dom.drop"):
                if stage not in trace_text:
                    raise RuntimeError(f"Missing native trace: {stage}")
            if "ole.register " in trace_text or "ole.late_register" in trace_text or "ole.legacy_register" in trace_text:
                raise RuntimeError("Visible OLE test used an early or different receiver")
            if "ole.receiver_style acceptfiles=true" in trace_text or "ole.enter_style acceptfiles=true" in trace_text:
                raise RuntimeError("Visible OLE receiver advertised legacy file drops")
            import re
            def stamps(stage):
                return [int(m.group(1)) for line in trace_text.splitlines()
                        if stage in line and (m := re.search(r"t_ms=(\d+)$", line))]
            visible = stamps("shell.visible shown=true")
            registered = stamps("ole.visible_register")
            if not visible or not registered or registered[0] < visible[0]:
                raise RuntimeError("OLE registration did not follow the visible-window transition")
            report["visible_registration_order"] = "PASS"
            report["visible_register_delay_ms"] = registered[0] - visible[0]
            entered = stamps("dom.enter phase=Hover")
            released = stamps("ole.drop callback=1")
            if not entered or not released or released[0] - entered[0] < 200:
                raise RuntimeError("DOM hover was not delivered before native release")
            report["pre_release_dom_ms"] = released[0] - entered[0]
            report["painted_hover"] = "PASS"
            if "alpha9-explorer-fixture" in trace_text:
                raise RuntimeError("Trace disclosed fixture name")
            report["native_windows_drop"] = "PASS"
            print("PASS: actual Explorer, trusted DOM hover and painted indicator before release, exact dropped bytes", flush=True)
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
