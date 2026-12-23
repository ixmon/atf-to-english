"""Shared ATF helpers: language/period normalisation and Unicode->CDLI-ASCII ATF."""
import re, unicodedata

LANG_NAME = {
    'sux': 'Sumerian', 'akk': 'Akkadian', 'hit': 'Hittite', 'elx': 'Elamite', 'xhu': 'Hurrian',
    'xht': 'Hattic', 'xlu': 'Luwian', 'hlu': 'Hieroglyphic Luwian', 'plq': 'Palaic', 'uga': 'Ugaritic',
    'arc': 'Aramaic', 'peo': 'Old Persian', 'grc': 'Greek', 'qpc': 'Proto-cuneiform', 'qpe': 'Proto-Elamite',
    'xur': 'Urartian', 'egy': 'Egyptian', 'qeb': 'Eblaite', 'qam': 'Amorite', 'xeb': 'Eblaite', 'qca': 'Canaanite', 'qur': 'Urartian', 'und': 'undetermined',
}
NAME_CODE = {v.lower(): k for k, v in LANG_NAME.items()}
NAME_CODE.update({'emesal': 'sux', 'sumerian (emesal)': 'sux', 'urartian': 'xur', 'luvian': 'xlu',
                  'hurrian': 'xhu', 'hattic': 'xht', 'eblaite': 'akk', 'akkadian?': 'akk', 'sumerian?': 'sux',
                  'proto-cuneiform': 'qpc', 'proto-elamite': 'qpe', 'undetermined': 'und'})
TLH_LG = {'Hit': 'hit', 'Akk': 'akk', 'Hur': 'xhu', 'Hat': 'xht', 'Luw': 'xlu', 'Sum': 'sux', 'Pal': 'plq'}

def base_lang(code):
    """'akk-x-neoass' -> 'akk', 'sux-x-emesal' -> 'sux', '%sb' etc -> 'akk'."""
    if not code: return None
    c = code.strip().lower().lstrip('%').split('-')[0].split('/')[0]
    if c in ('sb', 'ob', 'oa', 'ma', 'mb', 'na', 'nb', 'lb', 'a', 'akkgrc', 'ca', 'eakk', 'oakk', 'n'):
        return 'akk'
    if c in ('es', 'eg', 'su', 'suk'):
        return 'sux'
    return c or None

def lang_codes_from_names(s):
    """CDLI/ORACC catalogue language string -> list of codes."""
    out = []
    for part in re.split(r'\s*[;,/]\s*|\s+and\s+', s or ''):
        p = part.strip().lower()
        if not p: continue
        p2 = re.sub(r'\s*\(.*\)|\?', '', p).strip()
        code = NAME_CODE.get(p) or NAME_CODE.get(p2)
        if not code and re.search(r'assyrian|babylonian|akkadian', p2) and 'persian' not in p2: code = 'akk'
        if not code and 'sumerian' in p2: code = 'sux'
        if not code:
            for nm, cd in NAME_CODE.items():
                if p2.startswith(nm): code = cd; break
        if not code and (p2.startswith('with ') or 'epigraph' in p2): continue
        out.append(code or p2)
    return out

# Map ORACC / spelling variants onto CDLI catalogue labels (after date-paren strip).
# Keep only unambiguous synonyms; do not fold Persian↔Achaemenid or Seleucid↔Hellenistic.
PERIOD_ALIASES = {
    'Early Dynastic I-II': 'ED I-II',
    'Early Dynastic IIIa': 'ED IIIa',
    'Early Dynastic IIIA': 'ED IIIa',
    'Early Dynastic IIIb': 'ED IIIb',
    'Early Dynastic IIIB': 'ED IIIb',
    'Lagaš II': 'Lagash II',
    'Lagash II': 'Lagash II',
    'Neo Assyrian': 'Neo-Assyrian',
    'Neo Babylonian': 'Neo-Babylonian',
}

def norm_period(p, keep_uncertain=False):
    """CDLI-style period label: strip date parens, then fold ORACC aliases to CDLI names.

    'Ur III (ca. 2100-2000 BC)' -> 'Ur III'
    'Early Dynastic IIIb' -> 'ED IIIb'
    'ED IIIb (ca. 2500-2340 BC) ?' -> 'ED IIIb' (or 'ED IIIb?' if keep_uncertain)
    Leaves slash/or/comma compounds as their own labels after date-strip.
    """
    if not p: return None
    uncertain = bool(re.search(r'\?\s*$', p.strip()))
    p = re.sub(r'\s*\((?:ca\.|c\.)?[^)]*\d[^)]*\)\s*', ' ', p).strip()
    p = re.sub(r'\s+', ' ', p)
    p = re.sub(r'\?+\s*$', '', p).strip()
    p = p.rstrip('.').strip()
    if p.lower() in ('', 'none', 'unknown', 'uncertain', 'undetermined', 'unclear'): return p.lower() or None
    p = PERIOD_ALIASES.get(p, p)
    if keep_uncertain and uncertain and p:
        return p + '?'
    return p


def period_facet_key(p):
    """Dropdown/facet label: uncertain variants fold into the base period."""
    return norm_period(p, keep_uncertain=False)

SUBS = str.maketrans('₀₁₂₃₄₅₆₇₈₉ₓ', '0123456789x')
CHAR = {'š': 'sz', 'Š': 'SZ', 'ṣ': 's,', 'Ṣ': 'S,', 'ṭ': 't,', 'Ṭ': 'T,', 'ḫ': 'h', 'Ḫ': 'H',
        'ŋ': 'j', 'Ŋ': 'J', 'ś': "s'", 'Ś': "S'", 'ʾ': "'", 'ʿ': "'", '’': "'", 'ĝ': 'j', 'Ĝ': 'J', 'ḥ': 'h', 'Ḥ': 'H'}
ACC = {'á': ('a', '2'), 'à': ('a', '3'), 'é': ('e', '2'), 'è': ('e', '3'), 'í': ('i', '2'), 'ì': ('i', '3'),
       'ú': ('u', '2'), 'ù': ('u', '3'), 'Á': ('A', '2'), 'À': ('A', '3'), 'É': ('E', '2'), 'È': ('E', '3'),
       'Í': ('I', '2'), 'Ì': ('I', '3'), 'Ú': ('U', '2'), 'Ù': ('U', '3')}
_SIGN = re.compile(r"[^\s\-.{}\[\]()<>#!?*+:|/&⸢⸣]+")

def _acc_sign(m):
    s = m.group(0); idx = ''
    out = []
    for ch in s:
        if ch in ACC:
            v, i = ACC[ch]; out.append(v); idx = i
        else:
            out.append(ch)
    return ''.join(out) + idx

def to_cdli_ascii(atf):
    """Approximate conversion of Unicode ATF (ORACC/eBL/TLH style) to CDLI ASCII ATF.
    š->sz ṣ->s, ṭ->t, ḫ->h ŋ->j, subscript digits->digits, accented vowels (TLH/HethitologY
    convention á=2 à=3) -> index digits, half-brackets ⸢x⸣ -> x#."""
    if not atf: return atf
    s = unicodedata.normalize('NFC', atf)
    if any(c in s for c in ACC):
        s = _SIGN.sub(_acc_sign, s)
    s = ''.join(CHAR.get(c, c) for c in s).translate(SUBS)
    s = s.replace('⸢', '').replace('⸣', '#').replace('##', '#')
    return s
