"""
Display filter for cost wording.

WaterPoint does not estimate cost (core/costing/cost_mode.py). The advisory layers were
written when it did, and their text carries qualitative cost statements: "low CAPEX",
"lifecycle cost", "TOTEX", affordability classes and the like. With costs switched off
those statements are removed where the text is displayed:

  scrub_text(text)   reword known mixed phrases, then drop any sentence or segment that
                     still talks about cost
  scrubbed(st)       a proxy for the streamlit module (and the containers it returns)
                     that passes every displayed string through scrub_text and skips
                     elements whose label is itself a cost label

The layers' own logic and data are untouched, so nothing downstream changes. With costs
switched on, scrub_text returns its input and scrubbed(st) returns st.

"Capital" on its own (capital works, capital programme, deferring capital) is planning
language about timing and scope, not a cost estimate, and is kept.
"""
from __future__ import annotations

import re
from typing import Any

from core.costing.cost_mode import costs_enabled

COST = re.compile(
    r"\$|capex|opex|totex|\blcc\b|life-?cycle cost|whole-of-life|whole of life|\bcost|low-cost|"
    r"afford|expensive|\bcheap|capital intensity|capital-intensive|financial|"
    r"sinking fund|ratepayer|economic advantage|\beconomics\b|value for money|\bNPV\b|payback",
    re.I)

# Statements WaterPoint itself makes about not estimating cost are kept.
KEEP = re.compile(r"bill of quantities|does not estimate cost|not assessed here|not part of this ranking|"
                  r"non-cost|cost is not estimated|not estimated|not assessed|not used", re.I)

# Mixed phrases: keep the engineering content, drop the cost clause. Applied in order.
SWAPS = [
    (re.compile(r"Affordability (?:&|and) Risk", re.I), "Risk"),
    (re.compile(r"Low-Cost (S)tabilisation"), r"\1tabilisation"),
    (re.compile(r"low-cost (s)tabilisation"), r"\1tabilisation"),
    (re.compile(r"Energy / OPEX"), "Energy"),
    (re.compile(r"\b(?:Low to moderate|Low|Moderate|High|Minimal|Lower|Higher|Significant|Highest|Lowest) "
                r"(?:CAPEX|OPEX)(?: and (?:CAPEX|OPEX))?\s*(?:—|–|-|:)\s*(\w?)", re.I), lambda m: m.group(1).upper()),
    (re.compile(r"\s*/\s*lower civil CAPEX", re.I), ""),
    (re.compile(r"(?:Lower|Higher) CAPEX \(([^)]*)\)", re.I), lambda m: m.group(1)[:1].upper() + m.group(1)[1:]),
    (re.compile(r"\b(?:Low to moderate|Low|Moderate|High|Minimal) (?:CAPEX|OPEX)\.\s*(\w?)", re.I), lambda m: m.group(1).upper()),
    (re.compile(r"💰\s*"), ""),
    (re.compile(r"\s*\((?:lower|higher|low|high|lowest|highest)[- ]?(?:CAPEX|OPEX|cost)[^)]*\)", re.I), ""),
    (re.compile(r"\s+and (?:lower|lowest)-cost\b", re.I), ""),
    (re.compile(r",? and (?:lifecycle|whole-of-life) cost\b", re.I), ""),
    (re.compile(r"\bcost-effective(?:ly)?\b", re.I), "practical"),
    (re.compile(r"\bat (?:lower|low|minimal|modest) cost\b", re.I), ""),
    (re.compile(r"\bwithout (?:major|significant) capital cost\b", re.I), "without major civil works"),
]

_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9*_\"'(\[])")
_SEG = re.compile(r"\s+[·|]\s+")


def _scrub_line(line: str) -> str:
    if not COST.search(line) or KEEP.search(line):
        return line
    lead = line[:len(line) - len(line.lstrip())]
    body = line.strip()
    # keep a markdown bullet / heading marker if the rest survives
    m = re.match(r"^((?:[-*•]|\d+\.|#{1,6}|>)\s+)", body)
    marker, body = (m.group(1), body[m.end():]) if m else ("", body)
    # a short leading label ("Risk: ", "**Mit:** ", an emoji) belongs to the line, not to its first sentence
    m = re.match(r"^((?:[^\w\s*]+\s*)?(?:\*\*)?[A-Za-z][A-Za-z ]{1,18}:(?:\*\*)?\s+|[^\w\s*(\[\"']+\s+)", body)
    if m and not COST.search(m.group(1)):
        marker, body = marker + m.group(1), body[m.end():]
    segs = _SEG.split(body)
    kept = []
    for seg in segs:
        sents = [s for s in _SENT.split(seg) if not (COST.search(s) and not KEEP.search(s))]
        if sents:
            kept.append(" ".join(sents))
    out = " · ".join(kept).strip()
    out = re.sub(r"\s{2,}", " ", out).strip(" ·|—–-:")
    if out and out[0].islower() and marker:
        out = out[0].upper() + out[1:]
    # a bold label left with nothing after it ("**Risk:**") is noise
    if not out or re.fullmatch(r"(?:\*\*|__)?[^*_:]{0,40}:(?:\*\*|__)?", out) \
            or re.fullmatch(r"(?:\*\*|__)[^*_]{0,40}(?:\*\*|__):?", out):
        return ""
    return lead + marker + out


def scrub_text(text: Any) -> Any:
    """Remove cost wording from a display string. Non-strings are returned unchanged."""
    if not isinstance(text, str) or costs_enabled() or not text:
        return text
    if not COST.search(text):
        return text
    for pat, rep in SWAPS:
        text = pat.sub(rep, text)
    if "|" in text and "\n" in text and re.search(r"^\s*\|.*\|\s*$", text, re.M):
        # markdown table: drop rows that talk about cost, keep the rest intact
        return "\n".join(l for l in text.split("\n") if not (COST.search(l) and not KEEP.search(l)))
    lines = [_scrub_line(l) for l in text.split("\n")]
    out, blank = [], False
    for original, l in zip(text.split("\n"), lines):
        if l == "" and original.strip():
            continue                       # a line removed entirely
        if l.strip() == "":
            if blank:
                continue
            blank = True
        else:
            blank = False
        out.append(l)
    return "\n".join(out).strip("\n") if any(s.strip() for s in out) else ""


def _scrub_value(v: Any) -> Any:
    if isinstance(v, str):
        return scrub_text(v)
    try:
        import pandas as pd
        if isinstance(v, pd.DataFrame):
            df = v.copy()
            df = df[[c for c in df.columns if not (isinstance(c, str) and COST.search(c) and not KEEP.search(c))]]
            for c in df.columns:
                if pd.api.types.is_object_dtype(df[c]) or pd.api.types.is_string_dtype(df[c]):
                    df[c] = df[c].map(lambda x: scrub_text(x) if isinstance(x, str) else x)
            if len(df.columns):
                first = df.columns[0]
                mask = df[first].map(lambda x: not (isinstance(x, str) and x == ""))
                df = df[mask]
            return df
    except Exception:
        pass
    if isinstance(v, list):
        out = []
        for x in v:
            if isinstance(x, dict):
                d = {k: _scrub_value(val) for k, val in x.items()
                     if not (isinstance(k, str) and COST.search(k) and not KEEP.search(k))}
                vals = [val for val in d.values() if isinstance(val, str)]
                if vals and vals[0] == "":
                    continue               # the row's own label was a cost label
                out.append(d)
            else:
                out.append(_scrub_value(x))
        return out
    return v


_TEXT_CALLS = {"markdown", "write", "caption", "info", "warning", "error", "success", "text",
               "subheader", "header", "title", "metric", "code", "latex"}
_DATA_CALLS = {"dataframe", "table", "data_editor"}
_CONTAINER_TITLES = {"expander", "popover"}


class _Scrubbed:
    """Proxy around the streamlit module or a streamlit container."""

    def __init__(self, target):
        object.__setattr__(self, "_t", target)

    def __enter__(self):
        r = self._t.__enter__()
        return _wrap(r)

    def __exit__(self, *a):
        return self._t.__exit__(*a)

    def __setattr__(self, k, v):
        setattr(self._t, k, v)

    def __getattr__(self, name):
        attr = getattr(self._t, name)
        if not callable(attr):
            return attr

        def call(*args, **kwargs):
            if name in _TEXT_CALLS:
                if args and isinstance(args[0], str):
                    first = scrub_text(args[0])
                    if first == "" and args[0].strip():
                        return None        # the element was a cost statement or a cost label
                    args = (first,) + tuple(scrub_text(a) if isinstance(a, str) else a for a in args[1:])
                for k in ("help", "body", "label"):
                    if isinstance(kwargs.get(k), str):
                        kwargs[k] = scrub_text(kwargs[k])
                if name == "metric" and len(args) > 1 and isinstance(args[1], str) and args[1] == "":
                    return None
            elif name in _DATA_CALLS:
                if args:
                    args = (_scrub_value(args[0]),) + args[1:]
            elif name in _CONTAINER_TITLES:
                if args and isinstance(args[0], str):
                    args = (scrub_text(args[0]) or "Details",) + args[1:]
            elif name == "tabs":
                pass                        # tab sets are handled by the pages themselves
            return _wrap(attr(*args, **kwargs))
        return call


def _wrap(r):
    if r is None or isinstance(r, (str, bytes, int, float, bool)):
        return r
    if isinstance(r, (list, tuple)):
        return type(r)(_wrap(x) for x in r)
    if type(r).__name__ in ("DeltaGenerator", "StatusContainer", "Dialog"):
        return _Scrubbed(r)
    return r


def scrubbed(st_module):
    """Return a display-filtering proxy for streamlit when costs are off, else the module itself."""
    return st_module if costs_enabled() else _Scrubbed(st_module)
