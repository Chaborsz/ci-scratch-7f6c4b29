"""Trusted native file-input default behavior and redacted trace; local fixture only."""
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
out = root / "alpha9-default-results"
out.mkdir(exist_ok=True)
engine, = (root / "r2").rglob("servoshell.exe")
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0),
    functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root / "diagnostics")))
threading.Thread(target=server.serve_forever, daemon=True).start()
port = 17922
def req(method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
        method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=20) as result:
        return json.loads(result.read())["value"]

session = None
proc = None
report = {}
trace = out / "native-drop.trace"
trace.unlink(missing_ok=True)
files = {"alpha9-a.bin": bytes([0, 1, 2, 255, 128]), "alpha9-b.txt": b"alpha9 native default input"}
for name, data in files.items():
    (out / name).write_bytes(data)

with (out / "servo.log").open("wb") as log:
    try:
        profile = out / "profile"
        profile.mkdir(exist_ok=True)
        env = dict(os.environ, CGP_APP_MODE="1", CGP_NATIVE_DROP_TRACE=str(trace.resolve()))
        # Same opt-in preference and stylesheet as the portable web launcher.
        # The real ChatGPT origin guard remains unchanged, so this localhost
        # fixture does not enter the trusted-origin dedicated shell.
        proc = subprocess.Popen([str(engine), "--hard-fail", "--window-size", "720x520",
            "--config-dir", str(profile), "--pref", "dom_intersection_observer_enabled=true",
            "--user-stylesheet", str(root / "diagnostics" / "portable_placeholder.css"),
            f"--webdriver={port}", "about:blank"], cwd=engine.parent, env=env,
            stdout=log, stderr=subprocess.STDOUT)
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
        def js(script, args=[]):
            return req("POST", prefix + "/execute/sync", {"script":script,"args":args})
        cmd = ["powershell.exe", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass",
            "-File", str(root / "diagnostics" / "alpha9_native_drag.ps1"),
            "-TargetPid", str(proc.pid), "-File1", str(out / "alpha9-a.bin"),
            "-File2", str(out / "alpha9-b.txt")]
        for mode in ("default", "canceled", "disabled", "single"):
            req("POST", prefix + "/url", {"url":f"http://127.0.0.1:{server.server_port}/alpha9_file_input_fixture.html?{mode}"})
            for _ in range(40):
                if js("return !!window.report"): break
                time.sleep(.25)
            drag = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
            (out / f"ole-{mode}.log").write_text(drag.stdout + "\n" + drag.stderr, encoding="utf-8")
            if drag.returncode:
                raise RuntimeError(f"Native OLE source failed in {mode}: {drag.returncode}")
            for _ in range(40):
                data = js("return window.report")
                if data and (data.get("done") or mode in ("disabled","single") and data.get("over")):
                    break
                time.sleep(.25)
            # Allow queued events to settle before checking negative cases.
            time.sleep(.35)
            data = js("return window.report")
            report[mode] = data
            if not data or not data["over"] or data["error"]:
                raise RuntimeError(f"{mode}: no native hover or fixture error: {data}")
            if mode == "default":
                if data["changes"] != ["input", "change"] or not data["trusted"]:
                    raise RuntimeError("Expected trusted native input/change event pair")
                got = {f["name"]: bytes(f["bytes"]) for f in data["files"]}
                if got != files:
                    raise RuntimeError("Default selection bytes mismatch")
            elif data["changes"] or data["fileCount"]:
                raise RuntimeError(f"{mode}: native selection should not occur")
            if mode == "canceled" and not data["drop"]:
                raise RuntimeError("Canceled case did not exercise actual drop")
        trace_text = trace.read_text(encoding="utf-8")
        for stage in ("shell.hovered_file", "shell.dropped_file", "shell.flush",
                      "shell.forward", "dom.release", "dom.drop", "dom.default_file_input"):
            if stage not in trace_text:
                raise RuntimeError(f"Missing trace stage {stage}")
        if any(name in trace_text for name in files) or str(out) in trace_text:
            raise RuntimeError("Native trace leaks file name or path")
        print("PASS: trusted native default file input, cancellation, disabled/single constraints, private trace", flush=True)
    finally:
        (out / "report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
        if session:
            try: req("DELETE", "/session/" + session)
            except Exception: pass
        if proc and proc.poll() is None:
            proc.terminate()
            try: proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        server.shutdown()
        server.server_close()
