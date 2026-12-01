"""Publish complete, native-verified desktop packages with GitHub CLI in CI."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def main():
    directory = ROOT/'dist'
    required = ['handwriting-tool-windows-x64.zip', 'handwriting-tool-base.zip']
    for arch in ('arm64', 'x86_64'):
        required += [f'handwriting-tool-macos-{arch}.{ext}' for ext in ('zip', 'dmg')]
        report = json.loads((directory/f'macos-{arch}-verification.json').read_text())
        assert report['architecture']==arch and report['tk_gui'] and report['preview_matches']
        assert report['network_attempts']==0 and not report['external_modules']
    report = json.loads((directory/'windows-verification.json').read_text())
    assert report['vbs_windowless_launch'] and report['comprehensive_pages'] > 0
    tag = 'v'+(ROOT/'VERSION').read_text().strip()
    rows, checksums = [], []
    for name in required:
        path = directory/name
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        checksums.append(f'{digest}  {name}')
        rows.append(f'| [{name}](https://github.com/{os.environ["GITHUB_REPOSITORY"]}/releases/download/{tag}/{name}) | {path.stat().st_size:,} | `{digest}` |')
    (directory/'SHA256SUMS.txt').write_text('\n'.join(checksums)+'\n')
    notes = '''最新桌面发行包：包含公式常规体补字、角标间距、3 倍分辨率单次缩小、细笔画大括号及采样曲线支持。

- Windows x64：完整解压 ZIP，双击启动GUI.vbs；无需预装 Python、Office、LaTeX。
- macOS Apple Silicon 选 arm64，Intel 选 x86_64。打开 DMG 拖入 Applications，或解压 ZIP 后打开 Mojian.app；无需预装 Python。
- Mac 应用仅作临时签名，未进行 Apple Developer 签名或公证。系统拦截时，在“系统设置 → 隐私与安全性”审核后允许打开；不要求关闭系统安全功能。
- 基础字体、Python 和必要依赖随平台包附带，基础转换可离线；额外字体按需联网下载。
- 分别在 GitHub 托管的 Windows、Apple Silicon macOS 15、Intel macOS 15 上运行解包验证：PNG/PDF、预览、相对路径图片、GUI 启动和退出清理。JSON 验证报告随附；未验证所有系统版本或 Gatekeeper/下载隔离场景。macOS 建议 15 或更高。
- 字体及依赖授权位于 Windows 的 THIRD-PARTY/fonts/licenses，Mac .app 的 Contents/Resources/THIRD-PARTY 和字体目录；用户设置不在包内。

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
'''+ '\n'.join(rows)+'\n'
    body = ROOT/'tmp'/'release-notes.md'; body.parent.mkdir(exist_ok=True)
    body.write_text(notes, encoding='utf-8')
    command = ['gh','release','view',tag,'--json','targetCommitish,isDraft']
    existing = subprocess.run(command, capture_output=True, text=True)
    if existing.returncode==0:
        raise RuntimeError('Version already exists; increment VERSION rather than replace published packages')
    subprocess.run(['gh','release','create',tag,'--target',os.environ['GITHUB_SHA'],
                    '--title','墨笺 '+tag,'--notes-file',str(body),
                    *map(str, sorted(p for p in directory.iterdir() if p.is_file()))],check=True)


if __name__=='__main__':
    main()
