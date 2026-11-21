"""Local Mathtext layout adapter; no process-wide parser/constant patches."""
import threading
from types import FunctionType

import matplotlib
from matplotlib import _mathtext, font_manager as fm
from matplotlib.ft2font import LoadFlags

LOCK = threading.RLock()
_parser = None
_constants = {}


def _roomier_constants(state):
    base = _mathtext._get_font_constant_set(state)
    if base not in _constants:
        _constants[base] = type('Roomier' + base.__name__, (base,), {
            'delta': base.delta + .07,
            'script_space': base.script_space + .08,
            'sup1': base.sup1 + .10,
            'sub1': base.sub1 + .08,
            'sub2': base.sub2 + .10,
            'delta_integral': base.delta_integral + .025,
        })
    return _constants[base]


def _layout_parser():
    global _parser
    if _parser is None:
        # Reuse Matplotlib's complete script layout/collision algorithm, with
        # local constants. Copying function globals avoids mutating Matplotlib
        # constants or changing other applications' Mathtext parsers.
        original = _mathtext.Parser.subsuper
        if '_get_font_constant_set' not in original.__code__.co_names:
            raise RuntimeError('当前 Matplotlib 角标接口不兼容，请使用项目锁定版本')
        namespace = dict(original.__globals__, _get_font_constant_set=_roomier_constants)
        subsuper = FunctionType(original.__code__, namespace, original.__name__,
                                original.__defaults__, original.__closure__)
        parser_type = type('RoomierParser', (_mathtext.Parser,), {'subsuper': subsuper})
        _parser = parser_type()
    return _parser


def raster(expr, font_path, pixels, dpi):
    """Return a tight grayscale alpha raster and its baseline depth."""
    primary = fm.FontProperties(fname=font_path).get_fontconfig_pattern()
    # Explicit regular fallback: never let a caller's rcParams choose CM,
    # italic, bold or an unrelated system font for missing mathematical glyphs.
    settings = {'mathtext.fontset': 'custom', 'mathtext.fallback': 'stix',
                'mathtext.default': 'regular', 'text.hinting': 'none'}
    for role in ('rm', 'it', 'cal', 'sf', 'tt', 'bf', 'bfit'):
        settings['mathtext.' + role] = primary
    with matplotlib.rc_context(settings):
        prop = fm.FontProperties(fname=font_path, size=pixels*72/dpi)
        fonts = _mathtext.UnicodeFonts(prop, LoadFlags.NO_HINTING)
        # UnicodeFonts otherwise installs cmex10 even with STIX fallback.
        fonts.fontmap['ex'] = fm.findfont('STIXGeneral')
        box = _layout_parser().parse('$' + expr + '$', fonts, prop.get_size_in_points(), dpi)
        output = _mathtext.ship(box)
        vector = output.to_vector()
        used = tuple(sorted({glyph[0].fname for glyph in vector.glyphs}))
        return output.to_raster(antialiased=True), used
