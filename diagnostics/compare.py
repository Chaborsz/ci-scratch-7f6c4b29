import pathlib, subprocess, json
from PIL import Image
root = pathlib.Path.cwd()
out = root / 'results'
out.mkdir(exist_ok=True)
cases = ['literal fill','CSS fill root','CSS fill child','currentColor attr','currentColor CSS','internal symbol','hidden symbol','hidden group','CSS stroke','inline style']
report = {}
for variant in ('baseline','r1'):
    engines = list((root / variant).rglob('servoshell.exe'))
    if len(engines) != 1:
        raise RuntimeError(f'{variant}: expected one engine, got {engines}')
    engine = engines[0]
    for experimental in (False, True):
        label = variant + ('-experimental' if experimental else '-standard')
        image = out / (label + '.png')
        profile = root / ('profile-' + label)
        profile.mkdir(exist_ok=True)
        args = [str(engine), '--headless', '--exit', '--hard-fail', '--config-dir', str(profile), '--window-size', '720x320', '--device-pixel-ratio', '1', '--output', str(image)]
        if experimental:
            args.append('--enable-experimental-web-platform-features')
        args.append((root / 'diagnostics/svg-isolation.html').as_uri())
        with (out / (label + '.log')).open('wb') as log:
            try:
                completed = subprocess.run(args, cwd=engine.parent, stdout=log, stderr=subprocess.STDOUT, timeout=90)
            except subprocess.TimeoutExpired:
                report[label] = {'error':'timeout'}
                continue
        if completed.returncode or not image.exists():
            report[label] = {'error':f'exit {completed.returncode}, png={image.exists()}'}
            continue
        with Image.open(image) as im:
            im = im.convert('RGB')
            if im.size != (720,320):
                report[label] = {'error':f'unexpected image size {im.size}'}
                continue
            row = {}
            for i, name in enumerate(cases):
                x, y = 10 + 142*(i%5) + 66, 10 + 122*(i//5) + 60
                rgb = im.getpixel((x,y))
                row[name] = {'rgb':rgb, 'green':rgb[1]>200 and rgb[0]<50 and rgb[2]<50}
            report[label] = row
        print(label, json.dumps(report[label]), flush=True)
(out / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
print(json.dumps(report, indent=2))
if any('error' in r or not r['literal fill']['green'] for r in report.values()) or len(report)!=4:
    raise SystemExit('Diagnostic incomplete or positive control failed')
