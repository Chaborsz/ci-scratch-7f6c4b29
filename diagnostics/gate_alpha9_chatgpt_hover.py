"""Observe native OLE hover timing on the unauthenticated public ChatGPT page."""
import json
import os
import pathlib
import re
import subprocess
import time

root = pathlib.Path.cwd()
out = root / "alpha9-plain-loop-results" / "chatgpt-homepage"
out.mkdir(parents=True, exist_ok=True)
engine, = (root / "r2").rglob("servoshell.exe")
profile = out / "profile"
profile.mkdir(exist_ok=True)
fixture = out / "drag-fixture.bin"
fixture.write_bytes(bytes([0, 1, 2, 255, 128]))
trace_path = out / "native-drop.trace"
trace_path.unlink(missing_ok=True)
report = {
    "target": "https://chatgpt.com/",
    "authentication": "none",
    "webdriver": False,
    "app_mode": True,
    "native_hover_before_release": "INCONCLUSIVE",
}
proc = None
try:
    env = dict(os.environ, CGP_APP_MODE="1",
        CGP_NATIVE_DROP_MODE="ole-visible",
        CGP_NATIVE_DROP_TRACE=str(trace_path.resolve()))
    args = [str(engine), "--hard-fail", "--window-size", "720x520",
        "--config-dir", str(profile), "--pref",
        "dom_intersection_observer_enabled=true", "--user-stylesheet",
        str(root / "diagnostics" / "cgp_app_mode_probe.css"),
        "https://chatgpt.com/"]
    with (out / "servo.log").open("wb") as log:
        proc = subprocess.Popen(args, cwd=engine.parent, stdout=log,
            stderr=subprocess.STDOUT, env=env)
        time.sleep(30)
        if proc.poll() is not None:
            raise RuntimeError(f"Servo exited before drag: {proc.returncode}")
        context_cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(root / "diagnostics" / "R15-Context-Probe.ps1"),
            "-OutputPath", str(out / "context-report.json")]
        context = subprocess.run(context_cmd, capture_output=True, text=True, timeout=30)
        (out / "context-probe.log").write_text(context.stdout + "\n" + context.stderr, encoding="utf-8")
        if context.returncode:
            raise RuntimeError(f"Context probe failed ({context.returncode})")
        context_data = json.loads((out / "context-report.json").read_text(encoding="utf-8-sig"))
        app_processes = [p for p in context_data.get("processes", [])
            if p.get("name", "").lower() == "servoshell"]
        explorer_processes = [p for p in context_data.get("processes", [])
            if p.get("name", "").lower() == "explorer"]
        app_pids = {p["pid"] for p in app_processes}
        app_windows = [w for w in context_data.get("visible_windows", [])
            if w.get("pid") in app_pids and w.get("visible")]
        context_summary = {
            "capture_status": context_data.get("capture_status"),
            "os": context_data.get("os"),
            "display": context_data.get("display"),
            "servoshell": app_processes,
            "servoshell_windows": app_windows,
            "explorer": explorer_processes,
            "explorer_visible_window_count": context_data.get("detected_counts", {}).get("explorer_visible_windows"),
            "foreground": context_data.get("foreground"),
        }
        print("R15_CONTEXT " + json.dumps(context_summary, sort_keys=True), flush=True)
        cmd = ["powershell.exe", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass",
            "-File", str(root / "diagnostics" / "alpha9_explorer_drag.ps1"),
            "-TargetPid", str(proc.pid), "-File1", str(fixture),
            "-NoCopyModifier"]
        drag = subprocess.run(cmd, capture_output=True, text=True, timeout=100)
        (out / "ole.log").write_text(drag.stdout + "\n" + drag.stderr, encoding="utf-8")
        if drag.returncode:
            raise RuntimeError(f"Explorer drag failed ({drag.returncode}): {drag.stderr.strip()}")
except Exception as e:
    report["error"] = f"{type(e).__name__}: {e}"
finally:
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

def stamps(trace, stage):
    return [int(m.group(1)) for line in trace.splitlines()
            if stage in line and (m := re.search(r"t_ms=(\d+)$", line))]

if trace_path.exists():
    trace = trace_path.read_text(encoding="utf-8")
    entered = stamps(trace, "ole.enter callback=1")
    dropped = stamps(trace, "ole.drop callback=1")
    overs = stamps(trace, "ole.over")
    dom_enter = stamps(trace, "dom.enter phase=Hover")
    if entered and dropped:
        delay = dropped[0] - entered[0]
        report["ole_enter_to_drop_ms"] = delay
        report["ole_over_count"] = len(overs)
        report["dom_hover_enter_count"] = len(dom_enter)
        report["native_hover_before_release"] = "PASS" if delay >= 200 else "NO_PRE_RELEASE_HOVER"
    else:
        report["native_hover_before_release"] = "NO_COMPLETE_OLE_SEQUENCE"
        report["ole_enter_count"] = len(entered)
        report["ole_drop_count"] = len(dropped)
else:
    report["native_hover_before_release"] = "NO_TRACE"

(out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
print(json.dumps(report, sort_keys=True), flush=True)
