"""R13 normal event-loop Explorer drag gate; no WebDriver."""
import functools, http.server, json, os, pathlib, re, subprocess, threading, time, urllib.request

root=pathlib.Path.cwd()
out=root/"r13-normal-loop-results"
out.mkdir(exist_ok=True)
engine=root/"r13"/"servo"/"servoshell.exe"
if not engine.is_file(): raise RuntimeError("verified R13 engine missing")
state={"ready":threading.Event(),"report_ready":threading.Event(),"report":None}
lock=threading.Lock()
class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_POST(self):
        length=int(self.headers.get("Content-Length","0"))
        payload=self.rfile.read(length)
        if self.path=="/ready":
            state["ready"].set()
        elif self.path=="/report":
            try:
                body=json.loads(payload)
                with lock: state["report"]=body
                state["report_ready"].set()
            except Exception:
                self.send_error(400); return
        else:
            self.send_error(404); return
        self.send_response(204); self.end_headers()
server=http.server.ThreadingHTTPServer(("127.0.0.1",0),
    functools.partial(Handler,directory=str(root/"diagnostics")))
threading.Thread(target=server.serve_forever,daemon=True).start()
url=f"http://127.0.0.1:{server.server_port}/alpha9_r13_normal_loop_fixture.html"
profile=out/"profile"; profile.mkdir(exist_ok=True)
trace=out/"native-drop.trace"; trace.unlink(missing_ok=True)
source=out/"source"; source.mkdir(exist_ok=True)
payload=bytes([0,1,2,255,128]); file=source/"normal-loop-fixture.bin"; file.write_bytes(payload)
report={"status":"RUNNING","mode":"normal event loop","webdriver":False,"app_mode":True,"url":url}
proc=None
try:
    with (out/"servo.log").open("wb") as log:
        env=dict(os.environ,CGP_APP_MODE="1",CGP_NATIVE_DROP_MODE="ole",CGP_NATIVE_DROP_TRACE=str(trace.resolve()))
        proc=subprocess.Popen([str(engine),"--hard-fail","--window-size","720x520","--config-dir",str(profile),url],
            cwd=engine.parent,stdout=log,stderr=subprocess.STDOUT,env=env)
        if not state["ready"].wait(60): raise RuntimeError("fixture did not load")
        if proc.poll() is not None: raise RuntimeError(f"Servo exited: {proc.returncode}")
        cmd=["powershell.exe","-NoProfile","-STA","-ExecutionPolicy","Bypass","-File",
             str(root/"diagnostics"/"alpha9_explorer_drag.ps1"),"-TargetPid",str(proc.pid),
             "-File1",str(file),"-VerifyHoverPixel"]
        drag=subprocess.run(cmd,capture_output=True,text=True,timeout=120)
        (out/"ole.log").write_text(drag.stdout+"\n"+drag.stderr,encoding="utf-8")
        if drag.returncode: raise RuntimeError(f"Explorer visual hover gate failed ({drag.returncode})")
        if "PASS: hover indicator visible on screen before mouse release" not in drag.stdout:
            raise RuntimeError("pixel color was not confirmed before release")
        if not state["report_ready"].wait(30): raise RuntimeError("DOM drop report did not arrive")
    with lock: dom=state["report"]
    if dom.get("error"): raise RuntimeError("page could not read dropped file")
    enters=[e for e in dom["events"] if e["type"]=="dragenter"]
    overs=[e for e in dom["events"] if e["type"]=="dragover"]
    drops=[e for e in dom["events"] if e["type"]=="drop"]
    if not enters or not overs or len(drops)!=1: raise RuntimeError("trusted enter/over/exactly one drop required")
    if not all(e["trusted"] for e in enters+overs+drops): raise RuntimeError("native events were not trusted")
    if drops[0]["at"]-enters[0]["at"]<200: raise RuntimeError("DOM did not receive hover before release")
    if len(dom["files"])!=1 or dom["files"][0]["bytes"]!=list(payload): raise RuntimeError("dropped file bytes mismatch")
    tr=trace.read_text(encoding="utf-8")
    if "shell.ready r13=1 app_mode=true" not in tr: raise RuntimeError("not the app-mode R13 engine")
    if "ole.legacy_register" in tr: raise RuntimeError("legacy fallback unexpectedly enabled")
    if "alpha9_r13_normal_loop_fixture" in tr or "normal-loop-fixture" in tr: raise RuntimeError("native trace disclosed fixture name")
    def stamps(label):
        return [int(m.group(1)) for line in tr.splitlines() if label in line and (m:=re.search(r"t_ms=(\d+)$",line))]
    en,dr=stamps("ole.enter callback=1"),stamps("ole.drop callback=1")
    if not en or not dr or dr[0]-en[0]<200: raise RuntimeError("native OLE hover was not sustained before release")
    report.update(status="PASS",enter_to_drop_ms=dr[0]-en[0],dom_enter_to_drop_ms=round(drops[0]["at"]-enters[0]["at"],2),
        dom_enter_count=len(enters),dom_over_count=len(overs),file_bytes_verified=True)
    (out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print("PASS: normal non-WebDriver app loop painted hover before release; native OLE and DOM event traces verified",flush=True)
except Exception as e:
    report.update(status="FAIL",error=type(e).__name__+": "+str(e))
    if state["report"] is not None: report["dom"]=state["report"]
    (out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    raise
finally:
    if proc and proc.poll() is None:
        proc.terminate()
        try: proc.wait(timeout=10)
        except subprocess.TimeoutExpired: proc.kill(); proc.wait()
    if trace.exists(): pass
    server.shutdown();server.server_close()
