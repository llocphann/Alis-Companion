#!/usr/bin/env python3
"""Real GPU cast volumes, preserved jump/flight silhouettes and four-arm Octo."""
import os
from pathlib import Path
import runpy
import shutil
import signal
import struct
import subprocess
import tempfile
import zlib
ROOT=Path(__file__).resolve().parents[1]
if not os.environ.get('WAYLAND_DISPLAY'):
    print('SKIP: Companion GPU proof requires Wayland');raise SystemExit(0)
core=runpy.run_path(str(ROOT/'scripts/aqua-manual-visual-matrix.py'))
decode=runpy.run_path(str(ROOT/'scripts/aqua-private-painted-alpha-model.py'))['png_alpha']

def rgba_verified(raw):
    width, height, alpha = decode(raw)
    assert (width, height) == (512, 512), 'RGBA_UNQUALIFIED'
    pos, pieces = 8, []
    while pos < len(raw):
        count = struct.unpack_from('>I', raw, pos)[0]
        kind = raw[pos + 4:pos + 8]
        if kind == b'IDAT':
            pieces.append(raw[pos + 8:pos + 8 + count])
        pos += 12 + count
    expected = height * (1 + width * 4)
    dec = zlib.decompressobj()
    plain = dec.decompress(b''.join(pieces), expected + 1)
    assert len(plain) == expected and dec.eof and not dec.unused_data and not dec.unconsumed_tail, 'RGBA_UNQUALIFIED'
    output = bytearray(width * height * 4)
    prior = bytearray(width * 4)
    stride = width * 4
    for y in range(height):
        f = plain[y * (stride + 1)]
        row = bytearray(plain[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for j in range(stride):
            a = row[j - 4] if j >= 4 else 0
            b = prior[j]
            c = prior[j - 4] if j >= 4 else 0
            if f == 0:
                continue
            elif f == 1:
                row[j] = (row[j] + a) & 255
            elif f == 2:
                row[j] = (row[j] + b) & 255
            elif f == 3:
                row[j] = (row[j] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                d = (abs(p - a), abs(p - b), abs(p - c))
                row[j] = (row[j] + (a if d[0] == min(d) else b if d[1] == min(d) else c)) & 255
            else:
                raise AssertionError('RGBA_UNQUALIFIED')
        output[y * stride:(y + 1) * stride] = row
        prior = row
    assert output[3::4] == alpha, 'RGBA_UNQUALIFIED'
    return width, height, output
with tempfile.TemporaryDirectory(prefix='companion-volume-') as temporary:
    private=Path(temporary);shell,xdg=core['staged'](private)
    for name in ('modules','services','scripts'):
        (shell/name).unlink();shutil.copytree(ROOT/name,shell/name)
    (shell/'shell.qml').write_text('import Quickshell\nimport "scripts/aqua-fixtures/companions"\nShellRoot {CompanionVolumeProof {}}\n')
    env=core['private_env'](xdg,private/'unused.json')
    env.update(QT_QPA_PLATFORM='wayland',WAYLAND_DISPLAY=os.environ['WAYLAND_DISPLAY'],
        XDG_RUNTIME_DIR=os.environ['XDG_RUNTIME_DIR'],QT_QUICK_BACKEND='rhi',QSG_RHI_BACKEND='opengl',
        QT_QUICK_CONTROLS_STYLE='Basic',QT_QPA_PLATFORMTHEME='generic',QT_NO_XDG_DESKTOP_PORTAL='1',COMPANION_VOLUME_OUTPUT=str(private))
    with (private/'test.log').open('w') as log:
        p=subprocess.Popen(['dbus-run-session','--','qs','--path',str(shell/'shell.qml')],cwd=ROOT,env=env,
            stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        try:code=p.wait(timeout=20)
        except subprocess.TimeoutExpired:code=-1
        finally:
            if p.poll() is None:os.killpg(p.pid,signal.SIGTERM);p.wait(timeout=3)
    log=(private/'test.log').read_text()
    if code or 'COMPANION_VOLUME=PASS' not in log or any(s in log for s in ('COMPANION_VOLUME=FAIL','ReferenceError:','TypeError:','Binding loop','Unable to assign')):
        print(log[-5000:]);raise SystemExit('Companion GPU volume proof failed')
    counts=[]
    for actor in range(2):
        areas=[];raws=[]
        for pose in range(5):
            raw=(private/f'pose-{actor*5+pose}.png').read_bytes();raws.append(raw)
            w,h,alpha=decode(raw);assert (w,h)==(304,304)
            painted=[(j%w,j//w) for j,a in enumerate(alpha) if a>=128];assert len(painted)>12000
            width=max(x for x,y in painted)-min(x for x,y in painted)+1
            height=max(y for x,y in painted)-min(y for x,y in painted)+1
            assert .70<width/height<1.45,'jump/flight lost its round 3D silhouette'
            if actor==1:
                assert sum(a>=220 for a in alpha)>=len(painted)*.87,'Octo head remains overly faint'
            areas.append(len(painted))
        assert min(areas[1:3])>=areas[0]*.72,'jump/flight flattened the liquid volume'
        assert len(set(raws))==5,'poses, quality tiers or live theme failed to change the material'
        counts.append(areas)
    for index in range(4):
        w,h,alpha=decode((private/f'arm-{index}.png').read_bytes())
        painted=sum(a>=128 for a in alpha);opaque=sum(a==255 for a in alpha)
        assert painted>1000 and opaque>=painted*.95,'front tentacle exposes the one behind it'
    _,_,gripped=rgba_verified((private/'gripped.png').read_bytes());_,_,ungripped=rgba_verified((private/'ungripped.png').read_bytes())
    # Actual painted coils must cross the middle of the victim's opaque core.
    changed=sum(gripped[(y*512+x)*4:(y*512+x+1)*4]!=ungripped[(y*512+x)*4:(y*512+x+1)*4]
        for y in range(190,355) for x in range(145,370))
    assert changed>1500,'tentacles failed to wrap across Aqua'
    print('COMPANION_GPU_VOLUME_PASS Aqua/Octo jumpFlight clearOcto opaqueTentacles liveReflection twoTiers themeRetint frontBackGrip changedCore='+str(changed)+' areas='+str(counts))
