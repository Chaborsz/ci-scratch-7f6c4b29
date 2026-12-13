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
