import json
import unittest

import formula
from handwriting import markdown_to_blocks
from precise_plot import plot_image


class PlotAndBracesTests(unittest.TestCase):
    def test_curves_join_samples_without_changing_existing_line_types(self):
        data = dict(axes=False, xlim=[-1, 1], ylim=[-1, 1],
                    curves=[[[-1, 0], [0, 1], [1, 0]]],
                    lines=[{'from': [-1, -1], 'to': [1, -1], 'style': 'dashed'}])
        graph = plot_image(json.dumps(data), formula.DEFAULT_FONT, 20, 220, 220)
        self.assertTrue(any(graph.getpixel((x, y)) != (255, 255, 255, 255)
                            for x in range(108, 113) for y in range(36, 40)))
        self.assertNotEqual(graph.getpixel((73, 73)), (255, 255, 255, 255))
        self.assertEqual(graph.getpixel((110, 110)), (255, 255, 255, 255))
        dashed = {graph.getpixel((x, 184)) for x in range(40, 180)}
        self.assertEqual(len(dashed), 2)
        data['curves'] = [[[0, 0], [2, 2]]]
        with self.assertRaises(ValueError):
            plot_image(json.dumps(data), formula.DEFAULT_FONT, 20, 220, 220)

    def test_curly_brace_width_is_independent_of_number_of_rows(self):
        def brace(h, char):
            return formula._make_brace(formula.DEFAULT_FONT, h, (0, 0, 0), char, 40)

        small, tall, right = brace(80, '{'), brace(200, '{'), brace(200, '}')
        self.assertEqual(small.width, tall.width)
        self.assertEqual(tall.width, right.width)
        for img in (small, tall, right):
            row = img.getchannel('A').crop((0, img.height // 4, img.width, img.height // 4 + 1))
            self.assertLessEqual(sum(v > 127 for v in row.getdata()), 3)

    def test_cases_accept_comparison_aliases_and_utf8_bom(self):
        raw = r'F(x)=\begin{cases}1,&x\lt0\\0,&x\gt0\end{cases}'
        self.assertEqual(markdown_to_blocks('\ufeff# Title'), markdown_to_blocks('# Title'))
        rendered = formula.render_formula(raw)
        self.assertGreater(rendered.height, 50)
