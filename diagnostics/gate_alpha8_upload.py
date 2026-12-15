"""File upload regression: local-only, real disk-backed File via WebDriver."""
import hashlib
import http.server
import json
import pathlib
import subprocess
import threading
import time
import urllib.request

root = pathlib.Path.cwd()
out = root / "alpha8-upload-results"
out.mkdir(exist_ok=True)
engine, = (root / "r2").rglob("servoshell.exe")
payload = bytes(range(256)) * 8193
file = out / "disk-fixture.bin"
file.write_bytes(payload)
digest = hashlib.sha256(payload).hexdigest()
received = []
class Server(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/":
            self.send_error(404)
            return
        data = b"<!doctype html><meta charset=utf-8><input id=f type=file><title>File upload regression</title>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def do_POST(self):
        self.connection.settimeout(15)
        size = int(self.headers.get("Content-Length", "-1"))
        if not 0 <= size <= len(payload) + 65536:
            self.send_error(400)
            return
        data = self.rfile.read(size)
        item = {"path": self.path, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                "contains_payload": payload in data}
        received.append(item)
        response = json.dumps(item).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)

server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
port = 17918
profile = out / "profile"
profile.mkdir(exist_ok=True)
def request(method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
        method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as res:
        return json.loads(res.read())["value"]

report = {}
session = None
proc = None
with (out / "servo.log").open("wb") as log:
    try:
        proc = subprocess.Popen([str(engine), "--headless", "--hard-fail",
            "--window-size", "720x520", "--config-dir", str(profile),
            f"--webdriver={port}", "about:blank"], cwd=engine.parent,
            stdout=log, stderr=subprocess.STDOUT)
        for _ in range(60):
            if proc.poll() is not None:
                raise RuntimeError(f"Servo exited: {proc.returncode}")
            try:
                request("GET", "/status")
                break
            except Exception:
                time.sleep(.5)
        else:
            raise RuntimeError("WebDriver readiness timeout")
        session = request("POST", "/session", {"capabilities":{"alwaysMatch":{},"firstMatch":[{}]}})["sessionId"]
        prefix = "/session/" + session
        def js(script, args=[]):
            return request("POST", prefix + "/execute/sync", {"script":script,"args":args})
        def run(label, source, multipart=False):
            request("POST", prefix + "/url", {"url":f"http://127.0.0.1:{server.server_port}/"})
            el = request("POST", prefix + "/element", {"using":"css selector","value":"#f"})
            ident = next(iter(el.values()))
            request("POST", prefix + "/element/" + ident + "/value", {"text":str(file),"value":list(str(file))})
            info = js("const f=document.querySelector('#f').files[0];return f?{name:f.name,size:f.size}:null")
            if not info or info["size"] != len(payload):
                raise RuntimeError(f"{label}: disk file selection failed: {info}")
            js("window.uploadResult=null; const f=document.querySelector('#f').files[0]; (async()=>{"+source+"})().then(v=>window.uploadResult={ok:true,v},e=>window.uploadResult={ok:false,error:String(e)});return true;")
            for _ in range(80):
                if proc.poll() is not None:
                    raise RuntimeError(f"{label}: Servo crashed: {proc.returncode}")
                result = js("return window.uploadResult")
                if result is not None:
                    break
                time.sleep(.25)
            else:
                raise RuntimeError(f"{label}: upload timeout")
            report[label] = result
            if not result["ok"]:
                raise RuntimeError(f"{label}: {result}")
            v = result["v"]
            if v["path"] != "/" + label or not (v["contains_payload"] if multipart else v["sha256"] == digest and v["size"] == len(payload)):
                raise RuntimeError(f"{label}: bytes mismatch {v}")
        run("fetch-file", "return await (await fetch('/fetch-file',{method:'POST',body:f})).json();")
        run("xhr-file", "return await new Promise((res,rej)=>{let x=new XMLHttpRequest();x.open('POST','/xhr-file');x.onload=()=>{try{res(JSON.parse(x.responseText))}catch(e){rej(e)}};x.onerror=()=>rej(new Error('XHR error'));x.send(f);});")
        run("fetch-form", "let d=new FormData();d.append('file',f);return await (await fetch('/fetch-form',{method:'POST',body:d})).json();", multipart=True)
        run("fetch-bytes", "return await (await fetch('/fetch-bytes',{method:'POST',body:await f.arrayBuffer()})).json();")
        print("PASS: real disk File via fetch, XHR, multipart, ArrayBuffer; exact bytes verified", flush=True)
    finally:
        (out / "report.json").write_text(json.dumps({"tests":report,"received":received},indent=2),encoding="utf-8")
        if session:
            try:
                request("DELETE", "/session/" + session)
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
