"""Native OLE drag through a delegated composer and overlay into real local HTTP uploads."""
import functools
import hashlib
import struct
import zlib
from urllib.parse import unquote
from email.parser import BytesParser
from email.policy import default
import http.server
import json
import pathlib
import subprocess
import threading
import time
import urllib.request

root = pathlib.Path.cwd()
out = root / "alpha9-delegated-results"
out.mkdir(exist_ok=True)
engine, = (root / "r2").rglob("servoshell.exe")
def chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))

png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(bytes([0, 255, 0, 0]))) + chunk(b"IEND", b"")
files = {"alpha9-a.png": png, "alpha9-b.txt": b"alpha9 native OLE delegated upload"}
received = []
class UploadServer(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(root / "diagnostics"), **kwargs)
    def do_POST(self):
        try:
            self.connection.settimeout(15)
            path = self.path.split("/")
            if len(path) != 3 or path[1] not in ("native-raw", "native-form", "native-xhr"):
                raise ValueError("unexpected endpoint")
            mode, name = path[1], unquote(path[2])
            expected = files[name]
            n = int(self.headers["Content-Length"])
            if not 0 <= n <= len(expected) + 65536:
                raise ValueError("invalid request size")
            data = self.rfile.read(n)
            if mode == "native-form":
                message = BytesParser(policy=default).parsebytes(
                    ("Content-Type: " + self.headers["Content-Type"] + "\r\nMIME-Version: 1.0\r\n\r\n").encode() + data)
                parts = list(message.iter_parts())
                if len(parts) != 1 or parts[0].get_filename() != name:
                    raise ValueError("invalid multipart filename or part count")
                data = parts[0].get_payload(decode=True)
            result = {"ok":data == expected,"size":len(data),
                      "sha256":hashlib.sha256(data).hexdigest(),"mode":mode,"name":name}
            received.append(result)
            response = json.dumps(result).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)
        except Exception as exc:
            self.send_error(400, str(exc))

server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), UploadServer)
threading.Thread(target=server.serve_forever, daemon=True).start()
port = 17921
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
        proc = subprocess.Popen([str(engine), "--hard-fail",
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
        req("POST", prefix + "/url", {"url":f"http://127.0.0.1:{server.server_port}/alpha9_delegated_upload_fixture.html"})
        for _ in range(40):
            result = req("POST", prefix + "/execute/sync", {"script":"return window.report || null","args":[]})
            if result and result.get("constructor") is not None:
                report["constructor"] = result["constructor"]
                break
            time.sleep(.25)
        if not report["constructor"] or not report["constructor"].get("pass"):
            raise RuntimeError(f"DragEvent constructor regression: {report}")
        for name, data in files.items():
            (out / name).write_bytes(data)
        cmd = ["powershell.exe", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass",
            "-File", str(root / "diagnostics" / "alpha9_native_drag.ps1"),
            "-TargetPid", str(proc.pid), "-File1", str(out / "alpha9-a.png"),
            "-File2", str(out / "alpha9-b.txt")]
        try:
            drag = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
            (out / "ole.log").write_text(drag.stdout + "\n" + drag.stderr, encoding="utf-8")
            if drag.returncode:
                raise RuntimeError(f"Native OLE source failed: {drag.returncode}")
            for _ in range(60):
                result = req("POST", prefix + "/execute/sync", {
                    "script": "return window.report || null", "args": []})
                report["dom"] = result
                if result and result.get("done"):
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
            if not any(e["itemCount"] == 2 and "Files" in e["types"] and
                       drops[0]["at"] - e["at"] >= 200 for e in hover):
                raise RuntimeError("No protected two-file hover sufficiently before release")
            if drops[0]["fileCount"] != 2 or drops[0]["itemCount"] != 2:
                raise RuntimeError("Files not grouped in native drop")
            if result.get("error") or not result.get("done"):
                raise RuntimeError(f"Delegated application upload failed: {result.get('error')}")
            if result["protectedErrors"] or result["boundaryErrors"]:
                raise RuntimeError("Protected mode or delegated drag target tracking failed")
            transitions = [e for e in enters if e.get("related") and
                           e.get("target") in ("overlay", "overlay-label")]
            if not transitions:
                raise RuntimeError("Missing real nested overlay transition with relatedTarget")
            for e in transitions:
                if not any(x["type"] == "dragleave" and x["target"] == e["related"] and
                           x["related"] == e["target"] and x["at"] >= e["at"] for x in events):
                    raise RuntimeError("Old target did not leave after new target entered")
            if not result.get("entrySupported"):
                raise RuntimeError("Native webkitGetAsEntry unavailable at default preferences")
            for key in ("files", "itemFiles", "entryFiles"):
                got = {f["name"]: bytes(f["bytes"]) for f in result[key]}
                if got != files:
                    raise RuntimeError(f"{key}: native dropped file bytes mismatch")
                for f in result[key]:
                    if f["type"] != ("image/png" if f["name"].endswith(".png") else "text/plain"):
                        raise RuntimeError("Native MIME type mismatch")
            if len(result["uploads"]) != 2 or len(received) != 6:
                raise RuntimeError("Expected six actual HTTP requests from dropped files")
            for u in result["uploads"]:
                expected = files[u["name"]]
                if bytes(u["read"]) != expected:
                    raise RuntimeError("FileReader byte mismatch")
                for method in ("raw","multipart","xhr"):
                    value=u[method]
                    if not value["ok"] or value["sha256"] != hashlib.sha256(expected).hexdigest():
                        raise RuntimeError(f"{method}: upload content mismatch")
            report["native_windows_drop"] = "PASS"
            print("PASS: delegated overlay transition, FileList, item and entry extraction, FileReader, Fetch, XHR and multipart uploads", flush=True)
        except Exception:
            report["native_windows_drop"] = "FAIL"
            try:
                report["dom"] = req("POST", prefix + "/execute/sync", {
                    "script": "return window.report || null", "args": []})
            except Exception:
                pass
            raise
    finally:
        report["received"] = received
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
