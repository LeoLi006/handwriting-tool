"""Build native Apple Silicon or Intel .app, verify the extracted ZIP, make DMG."""
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import uuid
import zipfile
from build_portable import ROOT, build as build_source


def run(*command, **kwargs):
    subprocess.run(list(map(str, command)), check=True, **kwargs)


def build():
    if sys.platform != 'darwin':
        raise RuntimeError('macOS native build host required')
    arch = platform.machine()
    if arch not in {'arm64', 'x86_64'}:
        raise RuntimeError('Unsupported architecture: '+arch)
    build_source()
    work = ROOT/'tmp'/('mac-build-'+uuid.uuid4().hex); work.mkdir(parents=True)
    with zipfile.ZipFile(ROOT/'dist'/'handwriting-tool-base.zip') as z:
        z.extractall(work)
    source = work/'handwriting-tool'
    licenses = source/'THIRD-PARTY'; licenses.mkdir()
    for dist in metadata.distributions():
        for f in dist.files or []:
            if any(token in f.name.lower() for token in ('license','copying','notice')):
                original = Path(dist.locate_file(f))
                if original.is_file():
                    target = licenses/(dist.metadata['Name']+'-'+f.name)
                    target.write_bytes(original.read_bytes())
    import sysconfig
    for candidate in (Path(sys.base_prefix)/'LICENSE.txt',
                      Path(sysconfig.get_path('stdlib'))/'LICENSE.txt'):
        if candidate.is_file(): shutil.copyfile(candidate, licenses/'Python-LICENSE.txt')
    build_info = dict(platform='macOS', architecture=arch, python=platform.python_version(),
                      dependencies={name: metadata.version(name) for name in
                                    ('Pillow','fonttools','matplotlib','numpy','tkinterdnd2','pyinstaller')},
                      source_commit=os.environ.get('GITHUB_SHA','local'), notarized=False)
    (source/'BUILD-INFO.json').write_text(json.dumps(build_info, indent=2)+'\n')
    output = work/'dist'
    run(sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--windowed', '--onedir',
        '--name', 'Mojian', '--osx-bundle-identifier', 'io.github.LeoLi006.handwriting-tool',
        '--target-architecture', arch, '--distpath', output, '--workpath', work/'pyinstaller',
        '--specpath', work, '--paths', source, '--collect-all', 'matplotlib',
        '--collect-all', 'tkinterdnd2', '--hidden-import', 'gui', '--hidden-import', 'mac_verification',
        '--add-data', f'{source / "fonts"}:fonts', '--add-data', f'{source / "examples"}:examples',
        '--add-data', f'{licenses}:THIRD-PARTY', '--add-data', f'{source / "BUILD-INFO.json"}:.',
        source/'mac_start.py')
    app = output/'Mojian.app'
    archive = ROOT/'dist'/f'handwriting-tool-macos-{arch}.zip'
    run('ditto', '-c', '-k', '--sequesterRsrc', '--keepParent', app, archive)
    extracted = work/'verify'; extracted.mkdir()
    run('ditto', '-x', '-k', archive, extracted)
    state = work/'state'; results = work/'results'
    env = {k:v for k,v in os.environ.items() if k in {'HOME','TMPDIR','LANG','DISPLAY','__CF_USER_TEXT_ENCODING'}}
    env.update(PATH='/usr/bin:/bin', MOJIAN_ISOLATED_STATE=str(state),
               PYTHONHOME='/nonexistent-host-python', PYTHONPATH='/nonexistent-host-site')
    run(extracted/'Mojian.app'/'Contents'/'MacOS'/'Mojian', '--self-test', results,
        env=env, cwd=work, timeout=240)
    report = json.loads((results/'verification.json').read_text())
    (ROOT/'dist'/f'macos-{arch}-verification.json').write_text(json.dumps(report, indent=2)+'\n')
    dmg_stage = work/'dmg'; dmg_stage.mkdir()
    run('ditto', app, dmg_stage/'Mojian.app')
    (dmg_stage/'Applications').symlink_to('/Applications')
    (dmg_stage/'使用说明.txt').write_text('将 Mojian.app 拖入 Applications 后打开。无需 Python、Office 或 LaTeX。\n未做 Apple 公证；如系统阻止，请在系统设置 > 隐私与安全性中审核后打开。\n配置和日志：~/Library/Application Support/Mojian/。\n仅验证原生 CI 环境，不保证所有 Mac 或 Gatekeeper 条件。\n', encoding='utf-8')
    dmg = ROOT/'dist'/f'handwriting-tool-macos-{arch}.dmg'
    run('hdiutil', 'create', '-volname', 'Mojian', '-srcfolder', dmg_stage, '-ov', '-format', 'UDZO', dmg)
    for artifact in (archive, dmg):
        artifact.with_suffix(artifact.suffix+'.json').write_text(json.dumps(dict(
            archive=artifact.name, bytes=artifact.stat().st_size,
            sha256=hashlib.sha256(artifact.read_bytes()).hexdigest(), **build_info), indent=2)+'\n')


if __name__ == '__main__':
    build()
