"""R14 ordinary app-mode drag loop, without WebDriver; compare Ctrl and no-Ctrl."""
import functools
import http.server
import json
import os
import pathlib
import re
import subprocess
import threading
import time

root = pathlib.Path.cwd()
out = root / "alpha9-plain-loop-results"
out.mkdir(exist_ok=True)
engine, = (root / "r2").rglob("servoshell.exe")
stylesheet = root / "diagnostics" / "cgp_app_mode_probe.css"
drag_script = root / "diagnostics" / "alpha9_explorer_drag.ps1"
fixture_file = out / "alpha9-plain-loop-fixture.bin"
fixture_file.write_bytes(bytes([0, 1, 2, 255, 128]))

def stamps(trace, stage):
    return [int(m.group(1)) for line in trace.splitlines()
            if stage in line and (m := re.search(r"t_ms=(\d+)$", line))]

def run_case(label, no_ctrl):
    case = out / label
    case.mkdir(exist_ok=True)
    trace_path = case / "native-drop.trace"
    trace_path.unlink(missing_ok=True)
    fixture_requested = threading.Event()

    class Handler(http.server.SimpleHTTPRequestHandler):
        def do_GET(self):
            if self.path.split("?", 1)[0] == "/alpha9_visual_hover_fixture.html":
                fixture_requested.set()
            return super().do_GET()
        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0),
        functools.partial(Handler, directory=str(root / "diagnostics")))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    profile = case / "profile"
    profile.mkdir(exist_ok=True)
    env = dict(os.environ, CGP_APP_MODE="1",
        CGP_NATIVE_DROP_MODE="ole-visible",
        CGP_NATIVE_DROP_TRACE=str(trace_path.resolve()))
    url = f"http://127.0.0.1:{server.server_address[1]}/alpha9_visual_hover_fixture.html"
    args = [str(engine), "--hard-fail", "--window-size", "720x520",
        "--config-dir", str(profile), "--pref",
        "dom_intersection_observer_enabled=true", "--user-stylesheet",
        str(stylesheet), url]
    report = {"case": label, "app_mode": True, "webdriver": False,
        "copy_modifier": not no_ctrl, "native_windows_drop": "NOT_TESTED"}
    proc = None
    with (case / "servo.log").open("wb") as log:
        try:
            proc = subprocess.Popen(args, cwd=engine.parent, stdout=log,
                stderr=subprocess.STDOUT, env=env)
            for _ in range(60):
                if proc.poll() is not None:
                    raise RuntimeError(f"Servo exited: {proc.returncode}")
                if fixture_requested.wait(.25):
                    break
            else:
                raise RuntimeError("Fixture load timeout")
            time.sleep(2)
            cmd = ["powershell.exe", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass",
                "-File", str(drag_script), "-TargetPid", str(proc.pid),
                "-File1", str(fixture_file), "-VerifyHoverPixel"]
            if no_ctrl:
                cmd.append("-NoCopyModifier")
            drag = subprocess.run(cmd, capture_output=True, text=True, timeout=100)
            (case / "ole.log").write_text(drag.stdout + "\n" + drag.stderr, encoding="utf-8")
            if drag.returncode:
                raise RuntimeError(f"Explorer drag failed ({drag.returncode}): {drag.stderr.strip()}")
            if "PASS: hover indicator visible on screen before mouse release" not in drag.stdout:
                raise RuntimeError("Screen hover pixel was not verified before release")
            report["painted_hover"] = "PASS"
            time.sleep(.25)
        except Exception as e:
            report["error"] = str(e)
        finally:
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            server.shutdown()
            server.server_close()

    if trace_path.exists():
        trace = trace_path.read_text(encoding="utf-8")
        (case / "native-drop.trace").write_text(trace, encoding="utf-8")
        required = (
            "shell.ready r14=1", "app_mode=true", "visible=true",
            "ole.visible_deferred", "shell.visible shown=true",
            "ole.visible_register", "ole.enter callback=1", "ole.over",
            "ole.drop callback=1", "dom.enter phase=Hover", "dom.drop canceled=true",
            "ole.receiver_style acceptfiles=false", "ole.enter_style acceptfiles=false"
        )
        missing = [x for x in required if x not in trace]
        visible, registered = stamps(trace, "shell.visible shown=true"), stamps(trace, "ole.visible_register")
        entered, dropped = stamps(trace, "dom.enter phase=Hover"), stamps(trace, "ole.drop callback=1")
        ok = not missing and visible and registered and registered[0] >= visible[0] and entered and dropped and dropped[0] - entered[0] >= 200 and report.get("painted_hover") == "PASS"
        if ok:
            report["native_windows_drop"] = "PASS"
            report["visible_registration_order"] = "PASS"
            report["visible_register_delay_ms"] = registered[0] - visible[0]
            report["pre_release_dom_ms"] = dropped[0] - entered[0]
            report["pre_release_dom_hover"] = "PASS"
        else:
            report["native_windows_drop"] = "FAIL"
            report["missing_trace_stages"] = missing
            report["pre_release_dom_hover"] = "FAIL"
    else:
        report["native_windows_drop"] = "FAIL"
        report["error"] = report.get("error", "Native trace missing")
    (case / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report

results = [
    run_case("with-copy-modifier", no_ctrl=False),
    run_case("without-copy-modifier", no_ctrl=True),
]
(out / "report.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
for result in results:
    print(json.dumps(result, sort_keys=True), flush=True)
if any(x.get("native_windows_drop") != "PASS" for x in results):
    raise SystemExit(1)
print("PASS: R14 ordinary app-mode event loop, with and without Ctrl", flush=True)
