"""UTF-8 sanitization helpers for 8-bit pdflatex and the LaTeX listings package."""

from __future__ import annotations

import re
import unicodedata

# Invisible/combining format characters that pdflatex cannot render (e.g. U+FE0F after U+2714).
_STRIP_CODEPOINTS = frozenset(
    list(range(0xFE00, 0xFE10))  # Variation Selectors
    + [0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2060, 0xFEFF]
)

_SYMBOL_TO_ASCII = {
    "\u00a0": " ",      # NBSP
    "\u2002": " ",      # en space
    "\u2003": " ",      # em space
    "\u2009": " ",      # thin space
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
    "\u2212": "-",      # minus
    "\u221e": "inf",    # infinity
    "\u2248": "~=",     # approx
    "\u2260": "!=",     # neq
    "\u2261": "==",     # equiv
    "\u2264": "<=",     # leq
    "\u2265": ">=",     # geq
    "\u00d7": "x",      # times
    "\u00f7": "/",      # div
    "\u00b1": "+/-",    # plus-minus
    "\u00b7": "*",      # middle dot
    "\u00b0": " deg",   # degree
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


def _fallback_ascii(ch: str) -> str:
    decomposed = unicodedata.normalize("NFKD", ch)
    ascii_only = "".join(c for c in decomposed if ord(c) < 128)
    return ascii_only if ascii_only else "?"


def sanitize_text_for_pdflatex(text: str, for_listings: bool = False) -> str:
    """Make text safe for 8-bit pdflatex (and pure 7-bit ASCII when inside listings)."""
    if not text:
        return text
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
        if not for_listings and 0x00C0 <= cp <= 0x024F:
            # Latin-1 / Latin Extended letters are handled by inputenc[utf8].
            out.append(ch)
            continue
        out.append(_fallback_ascii(ch))
    return "".join(out)


def sanitize_tex_for_pdflatex(tex_src: str) -> str:
    """Sanitize a LaTeX fragment for pdflatex, forcing listings blocks to pure ASCII."""
    if not tex_src or tex_src.isascii():
        return tex_src
    parts = _LST_BLOCK_RE.split(tex_src)
    result: list[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            result.append(sanitize_text_for_pdflatex(part, for_listings=True))
        else:
            result.append(sanitize_text_for_pdflatex(part, for_listings=False))
    return "".join(result)
