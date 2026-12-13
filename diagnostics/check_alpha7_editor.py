import json, pathlib, subprocess
from PIL import Image
root=pathlib.Path.cwd()
out=root/'alpha7-results'
out.mkdir(exist_ok=True)
engines=list((root/'alpha7-engine').rglob('servoshell.exe'))
assert len(engines)==1, engines
engine=engines[0]
fixture=(root/'diagnostics/alpha7-editor.html').as_uri()
modes=['initial','empty-caret','empty-range','empty-outer','none-range','abs-range','native-caret','real-range']
report={}
for setting in ('standard','editor'):
    profile=root/('alpha7-profile-'+setting)
    profile.mkdir(exist_ok=True)
    for mode in modes:
        label=setting+'-'+mode
        png=out/(label+'.png')
        args=[str(engine),'--headless','--hard-fail','--window-size','640x420','--device-pixel-ratio','1','--config-dir',str(profile),'--pref','dom_intersection_observer_enabled=true']
        if setting=='editor': args+=['--pref','dom_exec_command_enabled=true']
        with (out/(label+'.log')).open('wb') as log:
            p=subprocess.run(args+['--exit','--output',str(png),fixture+'?mode='+mode],cwd=engine.parent,stdout=log,stderr=subprocess.STDOUT,timeout=90)
        if p.returncode or not png.exists(): raise RuntimeError(label+' screenshot failed')
        im=Image.open(png).convert('RGB')
        assert im.size==(640,420),im.size
        counts={}
        for row,id in enumerate(('empty','none','abs','native','real')):
            top=10+row*80+18
            # Count exact fixture selection color and default pale-blue selection colors.
            pix=im.crop((20,top,460,top+38)).getdata()
            counts[id]=sum(1 for r,g,b in pix if 120<=r<=210 and g>=r+15 and b>=g+10)
        report[label]=counts
        print(label,json.dumps(counts),flush=True)
        (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print('Completed screenshot matrix; real-range positive control is required before negative interpretation')

# DOM selection is measured independently from the rendered screenshot.
import time, urllib.request
def req(port,method,path,data=None):
    body=None if data is None else json.dumps(data).encode()
    request=urllib.request.Request('http://127.0.0.1:'+str(port)+path,data=body,method=method,headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(request,timeout=15) as response:
        return json.loads(response.read())['value']
for i,setting in enumerate(('standard','editor')):
    port=17970+i
    profile=root/('alpha7-wd-'+setting)
    profile.mkdir(exist_ok=True)
    args=[str(engine),'--headless','--hard-fail','--window-size','640x420','--device-pixel-ratio','1','--config-dir',str(profile),'--pref','dom_intersection_observer_enabled=true']
    if setting=='editor': args+=['--pref','dom_exec_command_enabled=true']
    session=None
    with (out/(setting+'-webdriver.log')).open('wb') as log:
        proc=subprocess.Popen(args+[f'--webdriver={port}','about:blank'],cwd=engine.parent,stdout=log,stderr=subprocess.STDOUT)
        try:
            for _ in range(60):
                if proc.poll() is not None: raise RuntimeError('WebDriver exited')
                try: req(port,'GET','/status');break
                except Exception: time.sleep(.5)
            else: raise RuntimeError('WebDriver readiness timeout')
            session=req(port,'POST','/session',{'capabilities':{'alwaysMatch':{},'firstMatch':[{}]}})['sessionId']
            prefix='/session/'+session
            req(port,'POST',prefix+'/timeouts',{'pageLoad':30000,'script':10000})
            for mode in modes:
                req(port,'POST',prefix+'/url',{'url':fixture+'?mode='+mode})
                row=req(port,'POST',prefix+'/execute/sync',{'script':'return window.snapshot();','args':[]})
                report[setting+'-'+mode]={'pixels':report[setting+'-'+mode],'dom':row}
                (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
                print(setting,mode,json.dumps({'text':row['text'],'collapsed':row['collapsed'],'anchor':row['anchor'],'focus':row['focus'],'active':row['active']}),flush=True)
        finally:
            if session:
                try:req(port,'DELETE','/session/'+session)
                except Exception:pass
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=10)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
print('DOM and pixel matrix complete')
