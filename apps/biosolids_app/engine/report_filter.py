"""
Report filter for the no-cost basis.

BioPoint's PDF reports were written when the product estimated cost. With costs switched
off (engine/cost_basis.py) the report modules build their text and tables through the
Paragraph and Table defined here, which remove cost content where it is laid out:

  Paragraph   sentences that talk about cost are dropped; a paragraph left empty is marked
  Table       a column whose header is a cost label is dropped; a row whose first cell is a
              cost label is dropped; any other cost cell shows a dash

The engines and their numbers are untouched. With costs on, both are ReportLab's own classes.
"""
import re

from reportlab.platypus import Paragraph as _Paragraph, Table as _Table, TableStyle as _TableStyle
from reportlab.platypus import Spacer as _Spacer

try:
    from engine.cost_basis import costs_enabled
except ImportError:                                        # imported as a package
    from .cost_basis import costs_enabled

COST = re.compile(
    r"\$|capex|opex|totex|life-?cycle cost|whole-of-life|\bcost|low-cost|afford|expensive|\bcheap|"
    r"\beconomic|\brevenue|\bprice|\bpricing|\bNPV\b|payback|\btariff|gate fee|net annual value|"
    r"\bsavings?\b|value for money|\bfinancial|capital intensity|capital-intensive", re.I)
KEEP = re.compile(r"not estimated|does not estimate|quantities, not currency|non-cost", re.I)
SWAPS = [
    (re.compile(r"\bOPEX\s*(?:&amp;|&|and)\s*GHG\b", re.I), "GHG"),
    (re.compile(r"\bOperating Cost\s*(?:&amp;|&|and)\s*GHG\b", re.I), "GHG"),
    (re.compile(r"\bGHG\s*(?:&amp;|&|and)\s*OPEX\b", re.I), "GHG"),
    (re.compile(r"\bEconomics\s*(?:&amp;|&|and)\s*GHG\b", re.I), "GHG"),
    (re.compile(r"\bLowest risk\s*(?:&amp;|&|and)\s*cost\b", re.I), "Lowest risk"),
    (re.compile(r"\s*\((?:lower|higher|low|high|lowest|highest)[- ]?(?:CAPEX|OPEX|cost)[^)]*\)", re.I), ""),
    (re.compile(r"\bcost-effective(?:ly)?\b", re.I), "practical"),
]
_SENT = re.compile(r"(?<=[.!?;])\s+(?=(?:<[^>]+>)*[A-Z0-9(\"'\[])")
_TAG = re.compile(r"<[^>]+>")
_PAIRED = ("b", "i", "u", "font", "super", "sub", "strike", "a", "para", "span")


def _balanced(text: str) -> bool:
    for t in _PAIRED:
        if len(re.findall(rf"<{t}(?:\s[^>]*)?>", text)) != len(re.findall(rf"</{t}>", text)):
            return False
    return True


def is_cost(text: str) -> bool:
    return bool(COST.search(text)) and not KEEP.search(text)


def scrub(text):
    """Remove cost sentences from ReportLab paragraph text. Returns '' if nothing is left."""
    if not isinstance(text, str) or not text or costs_enabled() or not COST.search(text):
        return text
    for pat, rep in SWAPS:
        text = pat.sub(rep, text)
    if not is_cost(text):
        return text
    parts = re.split(r"(<br\s*/?>)", text)
    out = []
    for part in parts:
        if re.fullmatch(r"<br\s*/?>", part):
            out.append(part); continue
        kept = [s for s in _SENT.split(part) if not is_cost(_TAG.sub("", s)) and not is_cost(s)]
        out.append(" ".join(kept))
    res = "".join(out)
    res = re.sub(r"(?:<br\s*/?>\s*){2,}", "<br/>", res)
    res = re.sub(r"^(?:\s*<br\s*/?>)+|(?:<br\s*/?>\s*)+$", "", res).strip()
    if not _TAG.sub("", res).strip(" :—–-·•"):
        return ""
    if not _balanced(res):
        res = _TAG.sub("", res)
    return res


def Paragraph(text, style=None, *args, **kwargs):
    if costs_enabled() or not isinstance(text, str):
        return _Paragraph(text, style, *args, **kwargs)
    new = scrub(text)
    blank = (new == "" and text.strip() != "")
    try:
        p = _Paragraph(new, style, *args, **kwargs)
    except Exception:
        p = _Paragraph(_TAG.sub("", new), style, *args, **kwargs)
    p._cost_blank = blank
    return p


def _cell_text(c) -> str:
    if isinstance(c, str):
        return c
    if isinstance(c, _Paragraph):
        try:
            return c.getPlainText()
        except Exception:
            return ""
    if isinstance(c, (list, tuple)):
        return " ".join(_cell_text(x) for x in c)
    return ""


def _cell_is_cost(c) -> bool:
    if getattr(c, "_cost_blank", False):
        return True
    if isinstance(c, (list, tuple)):
        return bool(c) and all(_cell_is_cost(x) for x in c if isinstance(x, (str, _Paragraph)))
    if isinstance(c, str):
        return is_cost(c)
    return False


def _remap(cmd, col_map, row_map, ncols, nrows):
    """Re-index one TableStyle command after rows and columns were removed. None = drop it."""
    if len(cmd) < 3 or not (isinstance(cmd[1], tuple) and isinstance(cmd[2], tuple)):
        return cmd
    def ix(v, m, n, end):
        if not isinstance(v, int):
            return v
        if v < 0:
            return v
        if v in m:
            return m[v]
        # the index was removed: move to the nearest surviving index in the right direction
        later = [m[k] for k in sorted(m) if k > v]
        earlier = [m[k] for k in sorted(m) if k < v]
        if end:
            return earlier[-1] if earlier else None
        return later[0] if later else None
    (c0, r0), (c1, r1) = cmd[1], cmd[2]
    nc0, nr0 = ix(c0, col_map, ncols, False), ix(r0, row_map, nrows, False)
    nc1, nr1 = ix(c1, col_map, ncols, True), ix(r1, row_map, nrows, True)
    if None in (nc0, nr0, nc1, nr1):
        return None
    for a, b in ((nc0, nc1), (nr0, nr1)):
        if isinstance(a, int) and isinstance(b, int) and a >= 0 and b >= 0 and a > b:
            return None
    return (cmd[0], (nc0, nr0), (nc1, nr1)) + tuple(cmd[3:])


class _Nothing(_Spacer):
    """Stands in for a table whose every body row was cost content."""
    def __init__(self):
        super().__init__(1, 0)
    def setStyle(self, *_a, **_k):
        return None


class _FilteredTable(_Table):
    _col_map = None
    _row_map = None

    def setStyle(self, tblstyle):
        if self._col_map is not None:
            cmds = tblstyle.getCommands() if hasattr(tblstyle, "getCommands") else list(tblstyle)
            new = [c for c in (_remap(tuple(c), self._col_map, self._row_map, self._ncols, self._nrows)
                               for c in cmds) if c is not None]
            tblstyle = _TableStyle(new)
        return super().setStyle(tblstyle)


def Table(data, colWidths=None, rowHeights=None, style=None, **kwargs):
    if costs_enabled() or not data:
        return _Table(data, colWidths=colWidths, rowHeights=rowHeights, style=style, **kwargs)
    rows = [list(r) for r in data]
    ncols = max(len(r) for r in rows)
    header = rows[0]
    drop_cols = {j for j, c in enumerate(header) if j > 0 and _cell_is_cost(c)}
    if not drop_cols and len(rows) > 1 and _cell_is_cost(header[0]) and ncols == 2:
        drop_cols = set()                     # a two-column label/value table: handle by rows
    drop_rows = {i for i, r in enumerate(rows) if i > 0 and r and _cell_is_cost(r[0])}
    # a body row that is all cost cells apart from its label carries nothing
    for i, r in enumerate(rows):
        if i == 0 or i in drop_rows:
            continue
        rest = [c for j, c in enumerate(r) if j > 0 and j not in drop_cols]
        if rest and all(_cell_is_cost(c) for c in rest):
            drop_rows.add(i)
    if len(rows) - len(drop_rows) <= 1 and len(rows) > 1 and len(drop_rows) > 0 and len(rows) > 2:
        pass                                  # only the header would remain; keep the header row
    # a body row left with only dashes once its cost cells are blanked carries nothing
    for i, r in enumerate(rows):
        if i == 0 or i in drop_rows:
            continue
        rest = [c for j, c in enumerate(r) if j > 0 and j not in drop_cols]
        if rest and any(_cell_is_cost(c) for c in rest) and all(
                _cell_is_cost(c) or _cell_text(c).strip() in ("", "—", "-", "–") for c in rest):
            drop_rows.add(i)
    keep_c = [j for j in range(ncols) if j not in drop_cols]
    keep_r = [i for i in range(len(rows)) if i not in drop_rows]
    if len(rows) > 1 and len(keep_r) <= 1:
        return _Nothing()                      # nothing but the header is left
    if len(keep_c) <= 1 and ncols > 1:
        return _Nothing()                      # nothing but the label column is left
    if not drop_cols and not drop_rows:
        out = [[("—" if (_cell_is_cost(c) and i > 0) else c) for c in r] for i, r in enumerate(rows)]
        return _Table(out, colWidths=colWidths, rowHeights=rowHeights, style=style, **kwargs)
    out = []
    for i in keep_r:
        r = rows[i] + [""] * (ncols - len(rows[i]))
        out.append([("—" if (_cell_is_cost(r[j]) and i > 0) else r[j]) for j in keep_c])
    cw = colWidths
    if isinstance(colWidths, (list, tuple)) and len(colWidths) == ncols:
        kept = [colWidths[j] for j in keep_c]
        if all(isinstance(w, (int, float)) for w in colWidths) and sum(kept) > 0:
            scale = sum(colWidths) / sum(kept)
            kept = [w * scale for w in kept]
        cw = kept
    rh = rowHeights
    if isinstance(rowHeights, (list, tuple)) and len(rowHeights) == len(rows):
        rh = [rowHeights[i] for i in keep_r]
    col_map = {j: n for n, j in enumerate(keep_c)}
    row_map = {i: n for n, i in enumerate(keep_r)}
    t = _FilteredTable(out, colWidths=cw, rowHeights=rh, **kwargs)
    t._col_map, t._row_map = col_map, row_map
    if style is not None:
        t.setStyle(style if isinstance(style, _TableStyle) else _TableStyle(style))
    return t
