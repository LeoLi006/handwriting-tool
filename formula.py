# coding: utf-8
r"""
LaTeX 公式 -> 「手写风」二维图片 (基于 matplotlib 的 mathtext)

mathtext 只支持 LaTeX 的一个子集, 本模块负责:
  1. 语法归一化(花括号感知): \dfrac->\frac, \ge->\geq, \iff->\Leftrightarrow,
     \frac1{n'^2}->\frac{1}{n'^2} 等; 以及 cases/aligned/matrix 等环境的排版;
  2. 用自定义字体(默认 霞鹜文楷)把公式排成**二维**样式(帽子/角标/分数线/根号);
  3. 渲染成透明底 PNG, 并返回**基线**信息, 供排版器与正文文字对齐。

对外主要接口:
    render_formula(latex, font_path, font_size, dpi, color) -> Formula
    Formula.image    : PIL.Image (RGBA, 已裁紧)
    Formula.depth    : 基线以下的高度(像素)
    Formula.height   : 图片高度(像素)
    Formula.above    : 基线以上的高度(像素) = height - depth
"""

import os
import re
from contextvars import ContextVar
from functools import wraps
import numpy as np
from math_quality import LOCK as _quality_lock

import matplotlib
matplotlib.use("Agg")

from matplotlib import font_manager as fm
from PIL import Image, ImageDraw, ImageFont

_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_FONT = os.path.join(_HERE, "fonts", "LXGWWenKai-Regular.ttf")

_family_cache = {}


def _register(font_path):
    """把字体注册进 matplotlib, 返回其 family 名。"""
    if font_path not in _family_cache:
        if not os.path.exists(font_path):
            raise FileNotFoundError(font_path)
        fm.fontManager.addfont(font_path)
        _family_cache[font_path] = fm.FontProperties(fname=font_path).get_name()
    return _family_cache[font_path]


def _hex(color):
    if isinstance(color, (tuple, list)) and len(color) >= 3:
        return "#%02x%02x%02x" % tuple(int(c) for c in color[:3])
    return color


# ---------------------------------------------------------------------------
# 1. LaTeX -> mathtext 归一化
# ---------------------------------------------------------------------------

# 两参数命令(分数线/组合等): 统一写成 \frac{}{}
_TWOARG = {"frac", "dfrac", "tfrac", "cfrac", "binom", "overset", "underset"}

# 单参数命令: 统一补花括号, 如 \hat p -> \hat{p}
_ONEARG = {
    "sqrt", "hat", "widehat", "vec", "tilde", "widetilde", "bar", "overline",
    "underline", "dot", "ddot", "breve", "check", "acute", "grave",
    "mathring", "boldsymbol", "mathbf", "mathrm", "mathit", "mathcal",
    "mathbb", "mathfrak", "mathsf", "mathtt", "operatorname", "bcancel",
}
_ONEARG_ALIAS = {"text": "mathrm", "mbox": "mathrm", "operatorname": "mathrm"}

# 只保留内容、丢弃外层包裹的命令(兰姆达/花括号标注)
_DROP_WRAP = {"underbrace", "overbrace"}

# 简单名称映射
_CMD_MAP = {
    "dfrac": "frac", "tfrac": "frac", "cfrac": "frac",
    "ge": "geq", "le": "leq", "ne": "neq",
    "iff": "Leftrightarrow", "implies": "Rightarrow", "impliedby": "Leftarrow",
    "to": "rightarrow", "mapsto": "rightarrow", "gets": "leftarrow",
    "displaystyle": "", "limits": "", "nolimits": "",
    "big": "", "Big": "", "bigg": "", "Bigg": "",
    "left": "left", "right": "right",
}

# mathtext has no TeX fixed-size delimiter commands. Keep the delimiter itself;
# do not turn these into left/right, since fixed-size commands may be unpaired.
for _size in ('big', 'Big', 'bigg', 'Bigg'):
    for _side in ('l', 'r', 'm'):
        _CMD_MAP[_size + _side] = ''


def _match_brace(s, i):
    """s[i]=='{', 返回配对的 '}' 之后的下标。"""
    depth = 0
    j = i
    while j < len(s):
        if s[j] == '\\' and j + 1 < len(s) and s[j+1] in '{}':
            j += 2
            continue
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return len(s)


def _read_arg(s, i):
    """读取一个参数: 返回 (参数字符串, 新下标)。参数可为 {..} / 单字符 / 单命令。"""
    n = len(s)
    while i < n and s[i] == " ":
        i += 1
    if i >= n:
        return "", i
    if s[i] == "{":
        j = _match_brace(s, i)
        return s[i:j], j
    if s[i] == "\\":
        j = i + 1
        while j < n and s[j].isalpha():
            j += 1
        return s[i:j], j
    return s[i], i + 1


def _strip_braces(a):
    a = a.strip()
    if len(a) >= 2 and a[0] == "{" and a[-1] == "}":
        return a[1:-1]
    return a


def normalize(s: str) -> str:
    """把常见 LaTeX 归一化成 mathtext 能解析的形式(花括号感知)。"""
    s = s.strip()
    s = re.sub(r"^\$\$?", "", s)          # 去外层 $ 或 $$
    s = re.sub(r"\$\$?$", "", s)
    s = re.sub(r"\\begin\{[a-zA-Z*]+\}|\\end\{[a-zA-Z*]+\}", "", s)
    s = re.sub(r"\\\\\s*\[[^\]]*\]", r"\\\\", s)   # 去掉换行间距提示 \\[4pt]

    out, i, n = [], 0, len(s)
    while i < n:
        c = s[i]
        if c == "\\":
            j = i + 1
            while j < n and s[j].isalpha():
                j += 1
            name = s[i + 1:j]
            if name in _TWOARG:
                a1, j = _read_arg(s, j)
                a2, j = _read_arg(s, j)
                command = 'frac' if name in {'frac', 'dfrac', 'tfrac', 'cfrac'} else name
                out.append("\\%s{%s}{%s}" %
                           (command, normalize(_strip_braces(a1)),
                            normalize(_strip_braces(a2))))
                i = j
                continue
            if name in _DROP_WRAP:
                a1, j = _read_arg(s, j)
                if j < n and s[j] == "_":         # 吃掉 _{标签}
                    _, j = _read_arg(s, j + 1)
                out.append(normalize(_strip_braces(a1)))
                i = j
                continue
            if name in _ONEARG or name in _ONEARG_ALIAS:
                if name == 'sqrt' and s[j:].lstrip().startswith('['):
                    begin = s.index('[', j)
                    end = s.find(']', begin)
                    if end == -1:
                        raise ValueError('根号的次数括号不完整')
                    argument, j = _read_arg(s, end+1)
                    out.append(r'\sqrt[' + normalize(s[begin+1:end]) + ']{' + normalize(_strip_braces(argument)) + '}')
                    i = j
                    continue
                a1, j = _read_arg(s, j)
                out_name = _ONEARG_ALIAS.get(name, name)
                content = _strip_braces(a1)
                if name in {'text', 'mbox'}:
                    content = content.replace('$', '')
                out.append("\\%s{%s}" % (out_name, normalize(content)))
                i = j
                continue
            if name in _CMD_MAP:
                v = _CMD_MAP[name]
                out.append(("\\" + v) if v else "")
                i = j
                continue
            if name in {'lt', 'gt'}:
                out.append('<' if name == 'lt' else '>')
                i = j
                continue
            out.append(s[i:j])
            i = j
            continue
        out.append(c)
        i += 1

    res = "".join(out)
    res = res.replace(r"\!", "").replace(r"\/", "")
    res = re.sub(r"(?<!\\)\\ ", r"\\,", res)     # 控制空格 "\ " -> 细空格 "\,
    res = re.sub(r"\s+", " ", res).strip()
    return res


# ---------------------------------------------------------------------------
# 2. 二维渲染（精确记录基线）
# ---------------------------------------------------------------------------

class Formula:
    __slots__ = ("image", "depth", "source", "_master", "fonts")

    def __init__(self, image, depth, source):
        self.image = image
        self.depth = depth          # 基线以下像素
        self.source = source
        self._master = None
        self.fonts = ()

    def resized(self, size):
        """Always sample the retained high-resolution original, not a thumbnail."""
        size = tuple(max(1, int(v)) for v in size)
        master, depth = self._master or (self.image, self.depth)
        result = Formula(master.resize(size, Image.Resampling.LANCZOS),
                         round(depth * size[1] / master.height), self.source)
        result._master = (master, depth)
        result.fonts = self.fonts
        return result

    @property
    def height(self):
        return self.image.height

    @property
    def width(self):
        return self.image.width

    @property
    def above(self):
        return self.image.height - self.depth


_cache = {}
_font_versions = {}
_render_level = ContextVar('formula_render_level', default=0)
_quality_cache = {}


def _supersampled(fn):
    @wraps(fn)
    def render(latex, font_path=DEFAULT_FONT, font_size=40, dpi=150, color=(28,30,66)):
        with _quality_lock:
            if _render_level.get():
                return fn(latex, font_path, font_size, dpi, color)
            stat = os.stat(font_path)
            key = (latex, font_path, font_size, dpi, tuple(color), stat.st_mtime_ns, stat.st_size)
            if key in _quality_cache:
                return _quality_cache[key]
            token = _render_level.set(1)
            try:
                # All recursive fractions/environments/boxes compose at 3x;
                # only the completed expression is reduced to display pixels.
                high = fn(latex, font_path, font_size*3, dpi*3, color)
            finally:
                _render_level.reset(token)
                # Leaf images are high resolution too. Keep only completed
                # expressions in the bounded cache, not every intermediate.
                _cache.clear()
            result = high.resized((round(high.width/3), round(high.height/3)))
            if len(_quality_cache) >= 96:
                _quality_cache.pop(next(iter(_quality_cache)))
            _quality_cache[key] = result
            return result
    return render

_ENV_FIND = re.compile(
    r"\\begin\{(cases|aligned|alignedat|gathered|split|matrix|pmatrix|"
    r"bmatrix|vmatrix|Bmatrix|array)\}(.*?)\\end\{\1\}", re.S)
_BRACED_ENVS = {"cases"}
_MATRIX_ENVS = {"matrix", "pmatrix", "bmatrix", "vmatrix", "Bmatrix", "array"}


def _make_brace(font_path, h, color, char='{', font_size=40):
    """Keep curly-brace pen width tied to the text, not the number of rows."""
    if char in '{}':
        scale = 4
        w = max(8, round(font_size * .42))
        pen = max(1, font_size * .045)
        mid = (h - 1) / 2
        inset = min(mid / 3, font_size * .23)
        left, stem, tip = pen, w * .46, w - pen - 1
        top = pen
        mask = Image.new('L', (w * scale, h * scale))
        draw = ImageDraw.Draw(mask)

        def bezier(a, b, c, d):
            for i in range(25):
                t = i / 24
                u = 1 - t
                yield tuple(u**3*p + 3*u*u*t*q + 3*u*t*t*r + t**3*s
                            for p, q, r, s in zip(a, b, c, d))

        upper = list(bezier((tip, top), (stem, top), (stem, top + inset / 2),
                            (stem, top + inset)))
        upper += list(bezier((stem, mid-inset), (stem, mid-inset/2),
                             (stem, mid), (left, mid)))
        points = upper + [(x, 2*mid-y) for x, y in reversed(upper[:-1])]
        draw.line([(round((w-1-x if char == '}' else x)*scale), round(y*scale))
                   for x, y in points], fill=255, width=max(1, round(pen*scale)), joint='curve')
        img = Image.new('RGBA', (w, h), tuple(color[:3]) + (255,))
        img.putalpha(mask.resize((w,h), Image.Resampling.LANCZOS))
        return img
    probe = ImageFont.truetype(font_path, 100)
    l, t, r, b = probe.getbbox(char)
    gh = max(1, b - t)
    size = max(12, int(round(100 * h / gh)))
    f = ImageFont.truetype(font_path, size)
    l, t, r, b = f.getbbox(char)
    img = Image.new("RGBA", (max(1, r - l) + 4, max(1, b - t) + 4), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.text((-l + 2, -t + 2), char, font=f, fill=tuple(color[:3]) + (255,))
    return img


def _render_environment(env, body, font_path, font_size, dpi, color):
    """排版 cases / aligned / matrix 等环境: 逐单元格渲染后二维拼装。"""
    body = re.sub(r"\\\\\s*\[[^\]]*\]", r"\\\\", body)        # 去行距提示
    if env == "array":
        body = re.sub(r"^\s*\{[^}]*\}", "", body)             # 去列格式
    rows = [r.strip() for r in body.split("\\\\")]
    rows = [r for r in rows if r]

    grid = []
    for r in rows:
        cells = []
        for c in r.split("&"):
            c = c.strip()
            if not c or c in (r"\ ", r"\quad"):
                cells.append(None)
                continue
            try:
                cells.append(render_formula(c, font_path, font_size, dpi, color))
            except Exception as exc:
                raise ValueError(f'{env} 第 {len(grid)+1} 行、第 {len(cells)+1} 列公式无法渲染：{c}；原因：{exc}') from exc
        grid.append(cells)
    if not grid:
        raise ValueError("空环境")

    ncol = max(len(r) for r in grid)
    gap = int(font_size * 0.4)
    row_gap = int(font_size * 0.2)
    col_w = [0] * ncol
    row_h, row_above = [], []
    for imgs in grid:
        above = max((im.above for im in imgs if im is not None), default=0)
        depth = max((im.depth for im in imgs if im is not None), default=0)
        extra = max(0, font_size - above - depth)
        for ci, im in enumerate(imgs):
            if im:
                col_w[ci] = max(col_w[ci], im.width)
        row_h.append(above + depth + extra)
        row_above.append(above + extra // 2)

    pad = int(font_size * 0.2)
    total_h = sum(row_h) + row_gap * (len(grid) - 1)

    # 先把左大括号画出来, 再按它的真实宽度预留左边距, 避免与首列重叠
    brace = None
    brace_w = 0
    delimiters = {'cases': ('{', ''), 'pmatrix': ('(', ')'), 'bmatrix': ('[', ']'),
                  'Bmatrix': ('{', '}'), 'vmatrix': ('|', '|')}
    left_char, right_char = delimiters.get(env, ('', ''))
    right_brace = _make_brace(font_path, total_h, color, right_char, font_size) if right_char else None
    if left_char:
        brace = _make_brace(font_path, total_h, color, left_char, font_size)
        brace_w = brace.width + int(font_size * 0.18)
    total_w = brace_w + sum(col_w) + gap * max(0, ncol - 1) + pad
    if right_brace:
        total_w += right_brace.width + pad

    canvas = Image.new("RGBA", (max(1, total_w), max(1, total_h)), (0, 0, 0, 0))
    y, top_above = 0, font_size
    for ri, imgs in enumerate(grid):
        h = row_h[ri]
        x = brace_w
        for ci, im in enumerate(imgs):
            if im is not None:
                oy = y + row_above[ri] - im.above
                canvas.alpha_composite(im.image, (x, oy))
                if ri == 0 and ci == 0:
                    top_above = oy + im.above
            x += col_w[ci] + gap
        y += h + row_gap

    if brace is not None:
        canvas.alpha_composite(brace, (0, (total_h - brace.height) // 2))
    if right_brace is not None:
        canvas.alpha_composite(right_brace, (total_w - right_brace.width, (total_h - right_brace.height) // 2))

    if env == 'cases':
        top_above = total_h // 2 + round(font_size * .25)
    depth = max(0, min(total_h, total_h - top_above))
    result = Formula(canvas, depth, env)
    result.fonts = tuple(sorted({font for row in grid for cell in row if cell for font in cell.fonts}))
    return result


def _compose(parts, font_size, gap):
    """把若干 Formula 按基线横向拼接成一个 Formula。"""
    above = max(p.above for p in parts)
    depth = max(p.depth for p in parts)
    h = above + depth
    w = sum(p.width for p in parts) + gap * (len(parts) - 1)
    canvas = Image.new("RGBA", (max(1, w), max(1, h)), (0, 0, 0, 0))
    x = 0
    for p in parts:
        canvas.alpha_composite(p.image, (int(x), int(above - p.above)))
        x += p.width + gap
    result = Formula(canvas, depth, "compose")
    result.fonts = tuple(sorted({font for part in parts for font in part.fonts}))
    return result


def _boxed_segments(text):
    """Find complete top-level boxes; environments recurse through their cells."""
    parts, start, index, depth, environment = [], 0, 0, 0, 0
    while index < len(text):
        match = re.match(r'\\(begin|end)\{[^}]+\}', text[index:])
        if match:
            environment += 1 if match[1] == 'begin' else -1
            index += match.end()
            continue
        box = re.match(r'\\(?:boxed|fbox)\s*\{', text[index:])
        if box and depth == 0 and environment == 0:
            brace = index + box.end() - 1
            end = _match_brace(text, brace)
            if end > len(text) or text[end - 1] != '}':
                raise ValueError('方框答案的花括号不完整')
            if index > start:
                parts.append(('tex', text[start:index]))
            parts.append(('box', text[brace + 1:end - 1]))
            index = start = end
            continue
        if text[index] == '\\':
            command = re.match(r'\\(?:[A-Za-z]+|.)', text[index:])
            index += command.end() if command else 1
            continue
        if text[index] == '{':
            depth += 1
        elif text[index] == '}':
            depth -= 1
        index += 1
    if parts and start < len(text):
        parts.append(('tex', text[start:]))
    return parts


def _frame_formula(formula, font_size, color):
    pad = max(6, round(font_size * 0.22))
    canvas = Image.new('RGBA', (formula.width + 2 * pad, formula.height + 2 * pad))
    canvas.alpha_composite(formula.image, (pad, pad))
    ImageDraw.Draw(canvas).rectangle((1, 1, canvas.width - 2, canvas.height - 2),
                                    outline=tuple(color[:3]) + (255,), width=max(1, round(font_size / 24)))
    result = Formula(canvas, formula.depth + pad, 'boxed')
    result.fonts = formula.fonts
    return result


@_supersampled
def render_formula(latex: str, font_path: str = DEFAULT_FONT, font_size: int = 40,
                   dpi: int = 150, color=(28, 30, 66)) -> Formula:
    """渲染单个公式, 返回 Formula。font_size 为像素(与正文一致)。"""
    stat=os.stat(font_path)
    stamp=(stat.st_mtime_ns,stat.st_size)
    previous=_font_versions.get(font_path)
    if previous is not None and previous!=stamp:
        _cache.clear();_family_cache.pop(font_path,None)
        fm.fontManager.ttflist[:]=[entry for entry in fm.fontManager.ttflist if os.path.normcase(entry.fname)!=os.path.normcase(font_path)]
        for cache in (getattr(fm,'_get_font',None),getattr(fm.fontManager,'_findfont_cached',None)):
            if hasattr(cache,'cache_clear'):cache.cache_clear()
    _font_versions[font_path]=stamp
    key = (latex.strip(), font_path, font_size, dpi, tuple(color),stamp)
    if key in _cache:
        return _cache[key]

    stripped = re.sub(r"^\$\$?", "", latex.strip())
    stripped = re.sub(r"\$\$?$", "", stripped).strip()

    # Mathtext cannot place our custom boxes inside fraction arguments.
    # Compose the owning fraction recursively instead of flattening the TeX.
    for match in re.finditer(r'\\(?:frac|dfrac|tfrac)\s*\{', stripped):
        brace = match.end()-1
        first_end = _match_brace(stripped, brace)
        second_start = first_end
        while second_start < len(stripped) and stripped[second_start].isspace():
            second_start += 1
        if second_start >= len(stripped) or stripped[second_start] != '{':
            continue
        second_end = _match_brace(stripped, second_start)
        numerator = stripped[brace+1:first_end-1]
        denominator = stripped[second_start+1:second_end-1]
        if not re.search(r'\\(?:boxed|fbox)\b', numerator+denominator):
            continue
        # Only handle a fraction outside enclosing braces/environments here.
        prefix = stripped[:match.start()]
        if prefix.count('{') != prefix.count('}') or r'\begin' in prefix:
            continue
        num = render_formula(numerator, font_path, max(12, round(font_size*.85)), dpi, color)
        den = render_formula(denominator, font_path, max(12, round(font_size*.85)), dpi, color)
        gap = max(4, round(font_size*.15)); width = max(num.width,den.width)+2*gap
        canvas = Image.new('RGBA',(width,num.height+den.height+4*gap))
        canvas.alpha_composite(num.image,((width-num.width)//2,0))
        bar_y = num.height+gap
        ImageDraw.Draw(canvas).line((0,bar_y,width,bar_y),fill=tuple(color[:3])+(255,),width=max(1,round(font_size*.045)))
        canvas.alpha_composite(den.image,((width-den.width)//2,num.height+3*gap))
        fraction = Formula(canvas,canvas.height-bar_y-round(font_size*.25),'fraction')
        parts=[]
        if prefix.strip(): parts.append(render_formula(prefix,font_path,font_size,dpi,color))
        parts.append(fraction)
        if stripped[second_end:].strip(): parts.append(render_formula(stripped[second_end:],font_path,font_size,dpi,color))
        result = _compose(parts,font_size,max(1,round(font_size*.1))) if len(parts)>1 else fraction
        _cache[key]=result
        return result

    boxes = _boxed_segments(stripped)
    if boxes:
        parts = []
        for kind, content in boxes:
            if not content.strip():
                continue
            piece = render_formula(content, font_path, font_size, dpi, color)
            parts.append(_frame_formula(piece, font_size, color) if kind == 'box' else piece)
        f = parts[0] if len(parts) == 1 else _compose(parts, font_size, int(font_size * .18))
        _cache[key] = f
        return f

    if re.fullmatch(r'(?:\s|\\(?:qquad|quad|[,;:!]))+', stripped):
        width = max(1, int(font_size * (2 * stripped.count(r'\qquad') + stripped.count(r'\quad') + .3)))
        return Formula(Image.new('RGBA', (width, 1)), 0, stripped)

    # 环境(cases/aligned/matrix...)可能出现在公式中间, 如 V(x)=\begin{cases}...
    # 拆成 文本片段 + 环境片段, 各自渲染后按基线横向拼接。
    segs, pos, found = [], 0, False
    for m in _ENV_FIND.finditer(stripped):
        found = True
        if m.start() > pos:
            segs.append(("tex", stripped[pos:m.start()]))
        segs.append(("env", m.group(1), m.group(2)))
        pos = m.end()
    if pos < len(stripped):
        segs.append(("tex", stripped[pos:]))
    if found:
        parts = []
        for seg in segs:
            if seg[0] == "tex":
                t = seg[1].strip()
                if t:
                    parts.append(render_formula(t, font_path, font_size, dpi,
                                                color))
            else:
                parts.append(_render_environment(seg[1], seg[2], font_path,
                                                 font_size, dpi, color))
        f = parts[0] if len(parts) == 1 else \
            _compose(parts, font_size, int(font_size * 0.18))
        _cache[key] = f
        return f

    expr = normalize(latex)
    if not expr:
        raise ValueError("空公式")

    _register(font_path)
    from math_quality import raster
    parsed, fonts = raster(expr, font_path, font_size, dpi)
    alpha = Image.fromarray(np.asarray(parsed.image).copy(), "L")
    if alpha.getbbox() is None:
        raise ValueError(f"渲染为空: {latex!r}")
    img = Image.new('RGBA', alpha.size, _hex(color))
    img.putalpha(alpha)
    depth = max(0, min(round(parsed.depth), img.height))

    f = Formula(img, depth, latex)
    f.fonts = fonts
    _cache[key] = f
    return f


if __name__ == "__main__":
    for t in [r"\hat{L}=\hat{\vec r}\times\hat{\vec p}=-i\hbar\,\vec r\times\nabla",
              r"\hat T=\frac{\hat p^2}{2\mu}=-\frac{\hbar^2}{2\mu}\nabla^2",
              r"[\hat L_x,\hat L_y]=i\hbar\hat L_z",
              r"\tilde\nu=R\left(\frac1{n'^2}-\frac1{n^2}\right)",
              r"U(\vec r)=U(r)\quad(\text{球对称})",
              r"V(x)=\begin{cases}V_1, & x<a\\ V_2, & x>a\end{cases}"]:
        f = render_formula(t)
        print(f"ok  {f.width}x{f.height} depth={f.depth}  <= {t}")
