"""Native frozen-app smoke checks; report facts, not a portability guarantee."""
import json
import os
from pathlib import Path
import platform
import sys
import warnings


def verify(base, output):
    assert sys.platform == 'darwin' and getattr(sys, 'frozen', False)
    output.mkdir(parents=True, exist_ok=True)
    attempts = []
    def audit(event, args):
        if event in {'socket.connect', 'socket.getaddrinfo', 'socket.bind'}:
            attempts.append(event)
            raise RuntimeError('Verification forbids network')
    sys.addaudithook(audit)
    from managed_output import generate_document
    from preview_cache import PreviewCache
    from PIL import Image, ImageChops
    import handwriting as hw
    # PyInstaller's macOS bundle splits symlinked data and binaries between
    # Contents/Resources and Contents/Frameworks. Validate against the whole
    # bundle, never the developer checkout or only one of these directories.
    bundle = Path(sys.executable).resolve().parent.parent
    assert bundle.name == 'Contents'
    assert Path(hw.FALLBACK).resolve().is_relative_to(bundle)
    assets = Path(hw.FALLBACK).resolve().parent.parent
    sample = assets/'examples'/'regression'/'参数对照.md'
    params = dict(jitter=.1, glyph_variation=.7)
    with warnings.catch_warnings(record=True):
        png = generate_document(sample, output/'png', **params)
        pdf = generate_document(sample, output/'pdf', export_format='pdf', **params)
        preview, _ = PreviewCache(output/'preview').get(sample, params, 1)
        with Image.open(png[0]) as full, Image.open(preview['paths'][0]) as first:
            assert ImageChops.difference(full, first).getbbox() is None
        assert png.page_count == pdf.page_count and not any(i['severity']=='错误' for i in png.issues)
        inputs = output/'inputs'; inputs.mkdir(exist_ok=True)
        Image.new('RGB', (100, 40), '#c43232').save(inputs/'local.png')
        document = inputs/'relative.md'
        document.write_text('# 离线相对图片\n\n![本地图片](local.png)', encoding='utf-8')
        local = generate_document(document, output/'relative', **params)
        assert not any(i['severity']=='错误' for i in local.issues)
        with Image.open(local[0]) as image:
            assert any(r>150 and g<80 and b<80 for r,g,b in image.convert('RGB').getdata())
    import gui
    root = gui.TkinterDnD.Tk() if gui.DND_OK else gui.tk.Tk()
    app = gui.App(root)
    temporary = Path(app._preview_dir.name)
    root.after(500, app._close); root.mainloop()
    assert not temporary.exists()
    external = []
    for module in list(sys.modules.values()):
        path = getattr(module, '__file__', None)
        if path and Path(path).is_file() and not Path(path).resolve().is_relative_to(bundle):
            external.append(Path(path).name)
    assert not external, external
    report = dict(platform='macOS', architecture=platform.machine(), system=platform.mac_ver()[0],
                  python=platform.python_version(), frozen=True, network_attempts=len(attempts),
                  external_modules=False, bundled_font=True, png_pages=png.page_count,
                  pdf_pages=pdf.page_count, preview_matches=True, relative_image=True,
                  tk_gui=True, preview_cleanup=True,
                  scope='native GitHub-hosted macOS runner; unsigned/ad-hoc app; not Gatekeeper/notarization test')
    (output/'verification.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
