"""UTF-8, control-character, and ASCII filename sanitization helpers for TeX engines."""

from __future__ import annotations

import hashlib
import os
import re
import unicodedata

# Invisible/combining format characters that pdflatex cannot render (e.g. U+FE0F after U+2714).
_STRIP_CODEPOINTS = frozenset(
    list(range(0xFE00, 0xFE10))  # Variation Selectors
    + [0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2060, 0xFEFF]
)

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_AR_CHAR = r"\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF"
_ARABIC_CHAR_RE = re.compile(rf"[{_AR_CHAR}]")
_ARABIC_RUN_RE = re.compile(
    rf"[{_AR_CHAR}](?:[{_AR_CHAR}0-9\u0660-\u0669\u06F0-\u06F9 \t،؛؟ـ\-:]*[{_AR_CHAR}،؛؟])?"
)

_SYMBOL_TO_ASCII = {
    "\u00a0": " ",      # NBSP
    "\u2002": " ",      # en space
    "\u2003": " ",      # em space
    "\u2009": " ",      # thin space
    "\u202f": " ",      # narrow NBSP
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "--",     # en dash
    "\u2014": "---",    # em dash
    "\u2015": "---",
    "\u2018": "'",
    "\u2019": "'",
    "\u201a": ",",
    "\u201c": '"',
    "\u201d": '"',
    "\u201e": '"',
    "\u2022": "*",      # bullet
    "\u2026": "...",    # ellipsis
    "\u2032": "'",      # prime
    "\u2033": '"',      # double prime
    "\u2190": "<-",
    "\u2191": "^",
    "\u2192": "->",
    "\u2193": "v",
    "\u2194": "<->",
    "\u21d0": "<=",
    "\u21d2": "=>",
    "\u21d4": "<=>",
    "\u2208": "in",     # element of
    "\u2209": "notin",
    "\u2211": "sum",    # summation
    "\u220f": "prod",   # product
    "\u2212": "-",      # minus
    "\u221a": "sqrt",   # radical
    "\u221e": "inf",    # infinity
    "\u2229": "and",    # intersection
    "\u222a": "or",     # union
    "\u2248": "~=",     # approx
    "\u2260": "!=",     # neq
    "\u2261": "==",     # equiv
    "\u2264": "<=",     # leq
    "\u2265": ">=",     # geq
    "\u2282": "sub",    # subset
    "\u2286": "subeq",  # subseteq
    "\u2295": "xor",    # oplus
    "\u2308": "ceil(",
    "\u2309": ")",
    "\u230a": "floor(",
    "\u230b": ")",
    "\u00d7": "x",      # times
    "\u00f7": "/",      # div
    "\u00b1": "+/-",    # plus-minus
    "\u00b2": "^2",
    "\u00b3": "^3",
    "\u00b7": "*",      # middle dot
    "\u00b0": " deg",   # degree
    "\u2070": "^0",
    "\u00b9": "^1",
    "\u2074": "^4",
    "\u2075": "^5",
    "\u2076": "^6",
    "\u2077": "^7",
    "\u2078": "^8",
    "\u2079": "^9",
    "\u2080": "_0",
    "\u2081": "_1",
    "\u2082": "_2",
    "\u2083": "_3",
    "\u2084": "_4",
    "\u2085": "_5",
    "\u2086": "_6",
    "\u2087": "_7",
    "\u2088": "_8",
    "\u2089": "_9",
    "\u03b1": "alpha",
    "\u03b2": "beta",
    "\u03b3": "gamma",
    "\u03b4": "delta",
    "\u03b5": "eps",
    "\u03b8": "theta",
    "\u03bb": "lambda",
    "\u03bc": "mu",
    "\u03c0": "pi",
    "\u03c3": "sigma",
    "\u03c4": "tau",
    "\u03c6": "phi",
    "\u03c9": "omega",
    "\u0394": "Delta",
    "\u03a3": "Sigma",
    "\u03a9": "Omega",
    "\u2713": "[OK]",   # check mark
    "\u2714": "[OK]",   # heavy check mark
    "\u2705": "[OK]",   # white heavy check mark
    "\u2611": "[OK]",   # ballot box with check
    "\u2715": "[X]",    # multiplication x
    "\u2716": "[X]",    # heavy multiplication x
    "\u2717": "[X]",    # ballot x
    "\u2718": "[X]",    # heavy ballot x
    "\u274c": "[X]",    # cross mark
    "\u274e": "[X]",    # cross mark button
    "\u26a0": "[!]",    # warning sign
    "\u26a1": "[!]",    # high voltage
    "\u2b50": "[*]",    # star
    "\u2605": "*",
    "\u2606": "*",
    "\u25cf": "*",
    "\u25cb": "o",
    "\u25a0": "#",
    "\u25a1": "[]",
    "\u25b6": ">",
    "\u25bc": "v",
    "\u2794": "->",
    "\u279c": "->",
    "\u27a1": "->",
    "\u27f6": "-->",
}

# Box-drawing characters U+2500..U+257F
for _cp in range(0x2500, 0x2580):
    _ch = chr(_cp)
    if _cp in (0x2500, 0x2501, 0x2504, 0x2505, 0x2508, 0x2509, 0x254C, 0x254D, 0x2550):
        _SYMBOL_TO_ASCII[_ch] = "-"
    elif _cp in (0x2502, 0x2503, 0x2506, 0x2507, 0x250A, 0x250B, 0x254E, 0x254F, 0x2551):
        _SYMBOL_TO_ASCII[_ch] = "|"
    else:
        _SYMBOL_TO_ASCII[_ch] = "+"

_LST_BLOCK_RE = re.compile(r"(\\begin\{lstlisting\}(?:\[[^\]]*\])?[\s\S]*?\\end\{lstlisting\})")


def strip_control_chars(text: str) -> str:
    """Remove raw ASCII control characters (except tab/LF/CR) that crash TeX."""
    if not text:
        return text
    return _CONTROL_CHAR_RE.sub("", text)


def _fallback_ascii(ch: str) -> str:
    decomposed = unicodedata.normalize("NFKD", ch)
    ascii_only = "".join(c for c in decomposed if ord(c) < 128)
    return ascii_only if ascii_only else "?"


def sanitize_text_for_pdflatex(text: str, for_listings: bool = False) -> str:
    """Make text safe for 8-bit pdflatex (and pure 7-bit ASCII when inside listings)."""
    if not text:
        return text
    text = strip_control_chars(text)
    if text.isascii():
        return text

    out: list[str] = []
    for ch in text:
        cp = ord(ch)
        if cp < 128:
            out.append(ch)
            continue
        if cp in _STRIP_CODEPOINTS:
            continue
        mapped = _SYMBOL_TO_ASCII.get(ch)
        if mapped is not None:
            out.append(mapped)
            continue
        if not for_listings and 0x00C0 <= cp <= 0x00FF:
            # Latin-1 accented letters are supported across both OT1 and T1 under inputenc[utf8].
            out.append(ch)
            continue
        out.append(_fallback_ascii(ch))
    return "".join(out)


def sanitize_display_for_pdflatex(text: str, fallback_label: str = "item") -> str:
    """Sanitize a display title/label for pdflatex, substituting a readable tag if all glyphs become '?'."""
    if not text:
        return text
    cleaned = sanitize_text_for_pdflatex(text, for_listings=False)
    if not text.isascii():
        stripped = cleaned.replace("?", "").strip(" _-.")
        if not stripped:
            digest = hashlib.md5(text.encode("utf-8", errors="replace")).hexdigest()[:6]
            return f"{fallback_label}_{digest}"
    return cleaned


def make_ascii_filename(filename: str, unique_seed: str) -> str:
    """Produce a pure-ASCII filename '<hash6>-<safe_stem><safe_ext>' without underscores for TeX staging."""
    stem, ext = os.path.splitext(filename)
    digest = hashlib.md5(unique_seed.encode("utf-8", errors="replace")).hexdigest()[:6]
    safe_stem = "".join(c if (c.isascii() and (c.isalnum() or c == "-")) else "-" for c in stem).strip("-")
    if not safe_stem:
        safe_stem = "file"
    safe_ext = "".join(c for c in ext if c.isascii() and (c.isalnum() or c == "."))
    return f"{digest}-{safe_stem[:48]}{safe_ext}"


def sanitize_tex_for_pdflatex(tex_src: str) -> str:
    """Sanitize a LaTeX fragment for pdflatex, forcing listings blocks to pure ASCII."""
    if not tex_src:
        return tex_src
    tex_src = strip_control_chars(tex_src)
    if tex_src.isascii():
        return tex_src
    parts = _LST_BLOCK_RE.split(tex_src)
    result: list[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            result.append(sanitize_text_for_pdflatex(part, for_listings=True))
        else:
            result.append(sanitize_text_for_pdflatex(part, for_listings=False))
    return "".join(result)


def contains_arabic(text: str) -> bool:
    """Return True if text contains any Arabic script characters."""
    return bool(text and _ARABIC_CHAR_RE.search(text))


def wrap_arabic_runs_in_plain_latex(escaped_text: str, macro: str = r"\cpAr") -> str:
    """Wrap Arabic script runs inside plain (already LaTeX-escaped) text in ``macro{...}``."""
    if not contains_arabic(escaped_text):
        return escaped_text
    return _ARABIC_RUN_RE.sub(lambda m: f"{macro}{{{m.group(0)}}}", escaped_text)


def wrap_arabic_runs_for_listings(code_text: str, macro: str = r"\cpAr") -> str:
    """Wrap Arabic script runs inside source code for listings' ``escapeinside={%*}{*)}``."""
    if not contains_arabic(code_text):
        return code_text
    return _ARABIC_RUN_RE.sub(lambda m: f"%*{macro}{{{m.group(0)}}}*)", code_text)


def _consume_braced_arg(text: str, start: int) -> int:
    """Return index right after balanced ``{...}`` starting at ``start``, skipping whitespace first."""
    n = len(text)
    i = start
    while i < n and text[i] in " \t":
        i += 1
    if i >= n or text[i] != "{":
        return start
    i += 1
    depth = 1
    while i < n and depth > 0:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        i += 1
    return i


def _consume_bracket_arg(text: str, start: int) -> int:
    """Return index right after optional ``[...]`` starting at ``start``."""
    n = len(text)
    i = start
    while i < n and text[i] in " \t":
        i += 1
    if i >= n or text[i] != "[":
        return start
    i += 1
    depth = 1
    while i < n and depth > 0:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        i += 1
    return i


_NON_DISPLAY_CMD_RE = re.compile(
    r"\\(?:cpAr|textarabic|label|ref|pageref|url|href|includegraphics|input|includepdf|typeout|lstinputlisting|begin|end)\b"
)
_VERBATIM_INLINE_RE = re.compile(r"\\(?:verb\*?|lstinline)(?:\[[^\]]*\])?(.)")


def _wrap_non_listing_latex(segment: str, macro: str) -> str:
    if not contains_arabic(segment):
        return segment
    out: list[str] = []
    n = len(segment)
    pos = 0
    chunk_start = 0

    def _flush(up_to: int) -> None:
        nonlocal chunk_start
        if up_to > chunk_start:
            out.append(wrap_arabic_runs_in_plain_latex(segment[chunk_start:up_to], macro=macro))
            chunk_start = up_to

    while pos < n:
        ch = segment[pos]
        if ch == "%" and (pos == 0 or segment[pos - 1] != "\\"):
            _flush(pos)
            nl = segment.find("\n", pos)
            end = n if nl == -1 else nl + 1
            out.append(segment[pos:end])
            pos = end
            chunk_start = pos
            continue

        if ch == "\\":
            mv = _VERBATIM_INLINE_RE.match(segment, pos)
            if mv:
                delim = mv.group(1)
                close = segment.find(delim, mv.end())
                if close != -1:
                    _flush(pos)
                    end = close + 1
                    out.append(segment[pos:end])
                    pos = end
                    chunk_start = pos
                    continue

            mc = _NON_DISPLAY_CMD_RE.match(segment, pos)
            if mc:
                _flush(pos)
                end = mc.end()
                end = _consume_bracket_arg(segment, end)
                end = _consume_braced_arg(segment, end)
                out.append(segment[pos:end])
                pos = end
                chunk_start = pos
                continue

        pos += 1

    _flush(n)
    return "".join(out)


def wrap_arabic_runs_for_latex(tex_src: str, macro: str = r"\cpAr") -> str:
    """Wrap Arabic runs safely across a LaTeX fragment, handling ``lstlisting`` and skipping commands/comments."""
    if not contains_arabic(tex_src):
        return tex_src
    parts = _LST_BLOCK_RE.split(tex_src)
    result: list[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            result.append(wrap_arabic_runs_for_listings(part, macro=macro))
        else:
            result.append(_wrap_non_listing_latex(part, macro=macro))
    return "".join(result)
