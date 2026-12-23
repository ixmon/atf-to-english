"""Shared text normalization for the ATF->English pipeline (pipeline-fix-20261212).

ONE implementation used by training data prep, tokenization (tokfix.encode_tgt / encode_atf), and eval/scoring
(norm_for_scoring), so references and predictions are normalized identically.

Deliberately NOT NFKC: NFKC would turn subscript digits (sux/akk index numbers), the fractions, the horizontal ellipsis
and the acute accent used in the corpus into other characters. The compatibility characters that really occur in the
pool are handled by an explicit table (COMPAT_MAP) and everything else is left alone (see PRESERVED_COMPAT).

Findings that drove the design (2026-12-12 audit of the 102,552-row pool, details recorded internally):
  * English targets: 326 rows contain hard-wrap newlines in mid-sentence, 7 tabs, 486 double spaces -> whitespace carries no
    meaning; collapse to single spaces.
  * U+2126 OHM SIGN occurs 25 times in 12 train rows (+1 val row), ALWAYS mid-word where s-dot is expected (kaOhmir=kasir,
    uOhmur=usur, MiOhmir=Misir...). NFC would turn it into Greek capital Omega, which is wrong. Mapped to s-dot (U+1E63).
  * ATF inputs: newlines separate ATF lines. They are kept in stored data (structure), and tokfix already turns them into a
    space at encode time (the model has never seen a newline). Only horizontal whitespace is normalized.
"""
import re, unicodedata

COMPAT_MAP = {
    0x2126: "\u1e63",   # OHM SIGN -> s with dot below (corpus encoding bug: 25/25 occurrences are mid-word s-dot)
    0x212A: "K",        # KELVIN SIGN (canonical equivalent of K)
    0x212B: "\u00c5",   # ANGSTROM SIGN (canonical equivalent of A-ring)
    0xFB00: "ff", 0xFB01: "fi", 0xFB02: "fl", 0xFB03: "ffi", 0xFB04: "ffl", 0xFB05: "st", 0xFB06: "st",   # ligatures
    0x200B: "", 0xFEFF: "", 0x2060: "",   # zero-width space / BOM / word joiner: no meaning here (0 occurrences today)
}
# Characters that NFKC would change but that carry meaning in this corpus -> intentionally left as they are.
PRESERVED_COMPAT = "\u2026\u00b4\u00ba\u00bd\u00bc\u00be\u2153\u2154\u215a\u00b9" + "".join(chr(c) for c in range(0x2080, 0x208A)) + "\u2093"

_ANY_WS = re.compile(r"\s+")
_HWS = re.compile(r"[^\S\n]+")        # any whitespace except newline (NBSP, NNBSP, tab, en/em/six-per-em spaces, ...)
_NL_RUN = re.compile(r"\s*\n\s*")

def _map(s):
    return s.translate(COMPAT_MAP)

def norm_target(s):
    """English side: compat map -> NFC -> every whitespace run (newline, tab, NBSP, double space) -> ' ' -> strip."""
    if not s: return s or ""
    return _ANY_WS.sub(" ", unicodedata.normalize("NFC", _map(s))).strip()

def norm_source(s):
    """ATF side (stored form): compat map -> NFC -> horizontal whitespace runs -> ' ', blank/space-padded line breaks -> single '\n', strip.
    Line structure is kept (tokfix.encode_atf turns it into a space at model time, exactly as before). No NFKC, no sign conversion."""
    if not s: return s or ""
    s = _HWS.sub(" ", unicodedata.normalize("NFC", _map(s)))
    return _NL_RUN.sub("\n", s).strip()

def norm_for_scoring(s):
    """Reference AND hypothesis normalizer for exact-match / chrF / BLEU. Same as norm_target."""
    return norm_target(s)

# ---- length / decode-cap profiles (one place; trainer --pipeline-profile reads this) ----
PROFILES = {
    "legacy": dict(max_source=512, max_target=512, max_new=192, score_norm=False),   # what Run 1-3 used (trainer defaults)
    "v2":     dict(max_source=1024, max_target=1024, max_new=512, score_norm=True),
    # v2-atf = v2 + ATF-side (source) normalization from atfnorm.py (atfnorm-20261212); English side identical to v2. Opt-in.
    "v2-atf": dict(max_source=1024, max_target=1024, max_new=512, score_norm=True, atf_norm=True),
}
