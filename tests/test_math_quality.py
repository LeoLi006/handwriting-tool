import unittest
from pathlib import Path

import matplotlib
from matplotlib import _mathtext
from PIL import Image, ImageChops

import formula
from math_quality import _roomier_constants


class MathQualityTests(unittest.TestCase):
    def test_resizing_samples_master_once_including_depth(self):
        original = formula.render_formula(r'\frac{1+x^{n+1}}{\sigma_{noise}^2}', font_size=32)
        master, depth = original._master
        self.assertGreater(master.width, original.width*2)
        small = original.resized((73, 29)).resized((51, 20))
        expected = master.resize((51, 20), Image.Resampling.LANCZOS)
        self.assertIsNone(ImageChops.difference(small.image, expected).getbbox())
        self.assertEqual(small.depth, round(depth*20/master.height))

    def test_transparent_composition_preserves_edge_alpha(self):
        image = Image.new('RGBA', (4, 5), (20, 30, 40, 128))
        part = formula.Formula(image, 1, 'test')
        result = formula._compose([part, part], 20, 2)
        self.assertEqual(result.image.getpixel((0, 0))[3], 128)
        boxed = formula._frame_formula(part, 20, (20, 30, 40))
        self.assertEqual(boxed.image.getpixel((6, 6))[3], 128)

    def test_fixed_regular_fallback_and_no_global_rc_changes(self):
        before = matplotlib.rcParams.copy()
        parser = _mathtext.Parser.subsuper
        with matplotlib.rc_context({'mathtext.fallback': 'cm', 'mathtext.bf': 'DejaVu Sans:bold'}):
            first = formula.render_formula(r'\infty+\sqrt{\alpha}+x_{noise}', font_size=31)
        names = [Path(path).name for path in first.fonts]
        self.assertIn('STIXGeneral.ttf', names)
        self.assertFalse(any('Bold' in name or name.startswith('cm') for name in names))
        self.assertEqual(before, matplotlib.rcParams.copy())
        self.assertIs(_mathtext.Parser.subsuper, parser)

    def test_script_spacing_constants_are_local_and_increased(self):
        from unittest.mock import patch
        base = _mathtext.FontConstantsBase
        values = (base.delta, base.sup1, base.sub1, base.sub2)
        with patch('matplotlib._mathtext._get_font_constant_set', return_value=base):
            constants = _roomier_constants(object())
        self.assertGreater(constants.delta, base.delta)
        self.assertGreater(constants.sup1, base.sup1)
        self.assertGreater(constants.sub1, base.sub1)
        self.assertEqual(values, (base.delta, base.sup1, base.sub1, base.sub2))

    def test_nested_scripts_and_integral_have_content_and_valid_baseline(self):
        for source in (r'x_{multi}^{n+1}+e^{x^{2}}', r'\int_{a_0}^{b_1} f(x)\,dx',
                       r'F(x)=\begin{cases}x_{ij}^2,&x>0\\0,&x\le0\end{cases}'):
            with self.subTest(source=source):
                result = formula.render_formula(source, font_size=24)
                self.assertIsNotNone(result.image.getbbox())
                self.assertTrue(0 <= result.depth <= result.height)
                self.assertTrue(result.fonts)
