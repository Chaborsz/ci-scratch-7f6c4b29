"""Local WebDriver constructor gate; does NOT certify the Windows OLE path."""
import functools
import http.server
import json
import pathlib
import subprocess
import threading
import time
import urllib.request

root = pathlib.Path.cwd()
out = root / "alpha9-results"
out.mkdir(exist_ok=True)
engine, = (root / "r2").rglob("servoshell.exe")
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0),
    functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root / "diagnostics")))
threading.Thread(target=server.serve_forever, daemon=True).start()
port = 17919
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
        proc = subprocess.Popen([str(engine), "--headless", "--hard-fail",
            "--window-size", "720x520", "--config-dir", str(profile),
            f"--webdriver={port}", "about:blank"], cwd=engine.parent,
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
        req("POST", prefix + "/url", {"url":f"http://127.0.0.1:{server.server_port}/alpha9_drag_fixture.html"})
        for _ in range(40):
            result = req("POST", prefix + "/execute/sync", {"script":"return window.report || null","args":[]})
            if result and result.get("constructor") is not None:
                report["constructor"] = result["constructor"]
                break
            time.sleep(.25)
        if not report["constructor"] or not report["constructor"].get("pass"):
            raise RuntimeError(f"DragEvent constructor regression: {report}")
        print("PASS: native DragEvent DOM constructor and DataTransfer; Windows drop untested", flush=True)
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
