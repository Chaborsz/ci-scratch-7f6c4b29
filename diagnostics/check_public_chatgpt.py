"""Anonymous public-page compatibility inspection; no sign-in, cookies or account data exported."""
import json, pathlib, subprocess, time, urllib.request, urllib.error
root=pathlib.Path.cwd()
out=root/'alpha5-site-results'
out.mkdir(exist_ok=True)
engine_paths=list((root/'r3-site').rglob('servoshell.exe'))
if len(engine_paths)!=1:
    raise RuntimeError('Expected one verified R3 runtime')
engine=engine_paths[0]
port=17932
profile=root/'anonymous-site-profile'
profile.mkdir(exist_ok=False)
report={'status':'NOT_TESTED'}
def req(method,path,data=None):
    body=None if data is None else json.dumps(data).encode()
    request=urllib.request.Request('http://127.0.0.1:'+str(port)+path,data=body,method=method,headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(request,timeout=15) as response:
        return json.loads(response.read())['value']
proc=subprocess.Popen([str(engine),'--headless','--hard-fail','--window-size','1640x900','--device-pixel-ratio','1','--config-dir',str(profile),'--pref','dom_exec_command_enabled=true',f'--webdriver={port}','about:blank'],cwd=engine.parent,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
session=None
try:
    for _ in range(40):
        if proc.poll() is not None: raise RuntimeError('engine exited before WebDriver ready')
        try:
            req('GET','/status')
            break
        except Exception:
            time.sleep(.5)
    else:
        raise RuntimeError('WebDriver startup timeout')
    session=req('POST','/session',{'capabilities':{'alwaysMatch':{},'firstMatch':[{}]}})['sessionId']
    prefix='/session/'+session
    req('POST',prefix+'/timeouts',{'pageLoad':45000,'script':15000})
    req('POST',prefix+'/url',{'url':'https://chatgpt.com/'})
    def js(script):
        return req('POST',prefix+'/execute/sync',{'script':script,'args':[]})
    ready=False
    for _ in range(15):
        ready=js("return location.origin === 'https://chatgpt.com' && !!document.querySelector('[contenteditable=true],[contenteditable=plaintext-only],textarea');")
        if ready: break
        time.sleep(2)
    if not ready:
        report={'status':'PUBLIC_PAGE_UNAVAILABLE_OR_NO_EDITOR','note':'No authentication, CAPTCHA bypass, retries or alternative user agents attempted.'}
    else:
        data=js(r"""const round=n=>Math.round(n*10)/10;
const box=e=>{let r=e.getBoundingClientRect();return {x:round(r.x),y:round(r.y),w:round(r.width),h:round(r.height)}};
const css=(e,pseudo)=>{try{const s=getComputedStyle(e,pseudo);return {display:s.display,visibility:s.visibility,opacity:s.opacity,color:s.color,fill:s.fill,stroke:s.stroke,width:s.width,height:s.height,whiteSpace:s.whiteSpace,overflow:s.overflow,maskImage:!!s.maskImage&&s.maskImage!=='none',contentType:s.content==='none'?'none':s.content==='normal'?'normal':'other',backgroundColor:s.backgroundColor,userSelect:s.userSelect};}catch(e){return {unsupported:true}}};
const all=[...document.querySelectorAll('svg')];
const sidebar=all.filter(e=>{const p=e.parentElement;if(!p)return false;let r=p.getBoundingClientRect();return r.width>0&&r.height>0&&r.left>=0&&r.left<250&&r.top>=0&&r.top<900;}).slice(0,60);
const icon=e=>{const u=e.querySelector('use');let h=u&&(u.getAttribute('href')??u.getAttributeNS('http://www.w3.org/1999/xlink','href'));return {box:box(e),parentBox:box(e.parentElement),viewBox:e.hasAttribute('viewBox'),widthAttr:e.hasAttribute('width'),heightAttr:e.hasAttribute('height'),css:css(e),parentCss:css(e.parentElement),use:!!u,hrefKind:h==null?'absent':h.startsWith('#')?'local':'other',localTarget:h&&h.startsWith('#')?!!document.getElementById(h.slice(1)):null,paths:e.querySelectorAll('path').length};};
const ed=document.querySelector('[contenteditable=true],[contenteditable=plaintext-only],textarea');
return {svgCount:all.length,sidebarCount:sidebar.length,sidebar:sidebar.map(icon),editor:{tag:ed.tagName,editable:ed.isContentEditable,box:box(ed),css:css(ed),before:css(ed,'::before'),after:css(ed,'::after'),selectionLength:getSelection()?.toString().length??0},viewport:{w:innerWidth,h:innerHeight}};""")
        report={'status':'PUBLIC_PAGE_INSPECTED','measurements':data}
except Exception as exc:
    report={'status':'DIAGNOSTIC_INCOMPLETE','exception_type':type(exc).__name__}
finally:
    if session:
        try: req('DELETE','/session/'+session)
        except Exception: pass
    if proc.poll() is None:
        proc.terminate()
        try: proc.wait(timeout=10)
        except subprocess.TimeoutExpired: proc.kill();proc.wait()
(out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report,ensure_ascii=True))
