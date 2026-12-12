import pathlib, subprocess, json
from PIL import Image
root = pathlib.Path.cwd()
out = root / 'r2-results'
out.mkdir(exist_ok=True)
engines = list((root / 'r2').rglob('servoshell.exe'))
if len(engines) != 1:
    raise RuntimeError(f'Expected one engine, got {engines}')
engine = engines[0]
cases = ['literal fill','CSS fill root','CSS fill child','currentColor attr','currentColor CSS','internal symbol','hidden symbol','hidden group','CSS stroke','inline style']
fixtures = {
    'svg-isolation': [(name, 76+142*(i%5), 70+122*(i//5), (0,255,0)) for i,name in enumerate(cases)],
    'svg-use-regression': [('shared green',76,70,(0,255,0)),('shared red',218,70,(255,0,0)),('literal red',360,70,(255,0,0)),('group translated',509,70,(0,255,0)),('group not duplicated',489,70,(48,48,48))]
}
report = {}
for experimental in (False, True):
    for fixture, checks in fixtures.items():
        label = fixture + ('-experimental' if experimental else '-standard')
        image = out / (label + '.png')
        profile = root / ('profile-r2-' + label)
        profile.mkdir(exist_ok=True)
        args = [str(engine),'--headless','--exit','--hard-fail','--config-dir',str(profile),'--window-size','720x320','--device-pixel-ratio','1','--output',str(image)]
        if experimental:
            args.append('--enable-experimental-web-platform-features')
        args.append((root/'diagnostics'/(fixture+'.html')).as_uri())
        with (out/(label+'.log')).open('wb') as log:
            try:
                p = subprocess.run(args,cwd=engine.parent,stdout=log,stderr=subprocess.STDOUT,timeout=90)
            except subprocess.TimeoutExpired:
                report[label]={'error':'timeout'}
                continue
        if p.returncode or not image.exists():
            report[label]={'error':f'exit {p.returncode}; png={image.exists()}'}
            continue
        with Image.open(image) as im:
            im=im.convert('RGB')
            if im.size != (720,320):
                report[label]={'error':f'unexpected dimensions {im.size}'}
                continue
            report[label]={}
            for name,x,y,expected in checks:
                rgb=im.getpixel((x,y))
                report[label][name]={'rgb':rgb,'expected':expected,'pass':max(abs(a-b) for a,b in zip(rgb,expected))<=10}
        print(label,json.dumps(report[label]),flush=True)
(out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
if len(report)!=4 or any('error' in r or not all(v['pass'] for v in r.values()) for r in report.values()):
    raise SystemExit('R2 visual regression gate failed')
print('PASS: 15/15 SVG pixel checks in both modes')
