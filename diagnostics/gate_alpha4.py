import json, pathlib, subprocess, time, urllib.request, urllib.error
from PIL import Image
root=pathlib.Path.cwd()
out=root/'alpha4-results'
out.mkdir(exist_ok=True)
engines=list((root/'r2').rglob('servoshell.exe'))
if len(engines)!=1: raise RuntimeError(f'Engine count: {engines}')
engine=engines[0]
fixture=(root/'diagnostics/alpha4.html').as_uri()
names=['href','xlink href','CSS variables','flex icon','CSS mask','width height attr','use explicit size','CSS path paint','fill CSS variable','inline control']
report={}
def request(port,method,path,body=None):
    data=None if body is None else json.dumps(body).encode()
    req=urllib.request.Request(f'http://127.0.0.1:{port}{path}',data=data,method=method,headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=20) as resp: return json.loads(resp.read())['value']
    except urllib.error.HTTPError as exc:
        raise RuntimeError(exc.read().decode(errors='replace')) from exc
for label in ('standard','editor','experimental'):
    experimental=label=='experimental'
    profile=root/('profile-alpha4-'+label)
    profile.mkdir(exist_ok=True)
    base=[str(engine),'--headless','--hard-fail','--window-size','720x520','--device-pixel-ratio','1','--config-dir',str(profile)]
    if experimental: base.append('--enable-experimental-web-platform-features')
    if label=='editor': base.extend(['--pref','dom_exec_command_enabled=true'])
    image=out/(label+'.png')
    row={}
    report[label]=row
    with (out/(label+'.log')).open('wb') as log:
        p=subprocess.run(base+['--exit','--output',str(image),fixture],cwd=engine.parent,stdout=log,stderr=subprocess.STDOUT,timeout=90)
    if p.returncode or not image.exists(): raise RuntimeError(f'{label}: screenshot failed {p.returncode}')
    with Image.open(image) as im:
        im=im.convert('RGB')
        if im.size!=(720,520): raise RuntimeError(f'Unexpected screenshot size {im.size}')
        row['svg']={}
        for i,name in enumerate(names):
            rgb=im.getpixel((76+142*(i%5),70+122*(i//5)))
            row['svg'][name]={'rgb':rgb,'pass':rgb[1]>200 and rgb[0]<50 and rgb[2]<50}
        rgb=im.getpixel((502,440))
        row['svg']['href precedence']={'rgb':rgb,'pass':rgb[1]>200 and rgb[0]<50 and rgb[2]<50}
        rgb=im.getpixel((644,440))
        row['svg']['empty href wins']={'rgb':rgb,'pass':all(abs(c-48)<=5 for c in rgb)}
        rgb=im.getpixel((502,320))
        row['svg']['reverse attribute order']={'rgb':rgb,'pass':rgb[1]>200 and rgb[0]<50 and rgb[2]<50}
        rgb=im.getpixel((644,320))
        row['svg']['missing modern target wins']={'rgb':rgb,'pass':all(abs(c-48)<=5 for c in rgb)}
    port=17870+('standard','editor','experimental').index(label)
    wd_profile=root/('profile-alpha4-wd-'+label)
    wd_profile.mkdir(exist_ok=True)
    args=base.copy()
    args[args.index('--config-dir')+1]=str(wd_profile)
    with (out/(label+'-webdriver.log')).open('wb') as log:
        proc=subprocess.Popen(args+[f'--webdriver={port}','about:blank'],cwd=engine.parent,stdout=log,stderr=subprocess.STDOUT)
        session=None
        try:
            for _ in range(60):
                if proc.poll() is not None: raise RuntimeError(f'WebDriver exited {proc.returncode}')
                try:
                    request(port,'GET','/status')
                    break
                except Exception: time.sleep(.5)
            else: raise RuntimeError('WebDriver readiness timeout')
            session=request(port,'POST','/session',{'capabilities':{'alwaysMatch':{},'firstMatch':[{}]}})['sessionId']
            prefix='/session/'+session
            request(port,'POST',prefix+'/url',{'url':fixture})
            def js(script,args=[]):
                return request(port,'POST',prefix+'/execute/sync',{'script':script,'args':args})
            row['menu']=js("""const m=document.querySelector('#menu'), t=document.querySelector('#menutext'), r=document.querySelector('#ref');return {menuWidth:m.getBoundingClientRect().width,textWidth:t.getBoundingClientRect().width,referenceWidth:r.getBoundingClientRect().width,scrollWidth:m.scrollWidth,clientWidth:m.clientWidth,whiteSpace:getComputedStyle(t).whiteSpace};""")
            row['editing']={}
            for name in ['plain','placeholder','plaintext']:
                try:
                    el=request(port,'POST',prefix+'/element',{'using':'css selector','value':'#'+name})
                    ident=next(iter(el.values()))
                    request(port,'POST',prefix+'/element/'+ident+'/click',{})
                    before=js("const e=document.getElementById(arguments[0]),s=getSelection();return {text:e.textContent,html:e.innerHTML,isContentEditable:e.isContentEditable,collapsed:s.isCollapsed,selection:s.toString()};",[name])
                    request(port,'POST',prefix+'/element/'+ident+'/value',{'text':'Servo test','value':list('Servo test')})
                    typed=js("const e=document.getElementById(arguments[0]);return {text:e.textContent,html:e.innerHTML};",[name])
                    request(port,'POST',prefix+'/element/'+ident+'/value',{'text':'\ue003','value':['\ue003']})
                    deleted=js("const e=document.getElementById(arguments[0]);return {text:e.textContent,html:e.innerHTML};",[name])
                    row['editing'][name]={'before':before,'typed':typed,'deleted':deleted,'pass':typed['text']=='Servo test' and deleted['text']=='Servo tes'}
                except Exception as exc: row['editing'][name]={'error':str(exc)}
        except Exception as exc: row['webdriver_error']=str(exc)
        finally:
            if session:
                try: request(port,'DELETE','/session/'+session)
                except Exception: pass
            if proc.poll() is None:
                proc.terminate()
                try: proc.wait(timeout=10)
                except subprocess.TimeoutExpired: proc.kill();proc.wait()
    print(label,json.dumps(row,ensure_ascii=True),flush=True)
    (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
if any(not r['svg']['inline control']['pass'] for r in report.values()): raise SystemExit('Positive render control failed')
if any('webdriver_error' in r for r in report.values()): raise SystemExit('WebDriver diagnostic incomplete')
if any(not v['pass'] for r in report.values() for v in r['svg'].values()): raise SystemExit('SVG regression failed')
for label in ('editor','experimental'):
    if len(report[label]['editing'])!=3 or not all(v.get('pass',False) for v in report[label]['editing'].values()): raise SystemExit('Editor regression failed: '+label)
print('PASS: 42 SVG samples, 6 required editing checks; standard mode recorded separately')
