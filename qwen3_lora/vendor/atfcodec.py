"""Reversible codec so diacritics survive the stock T5 SentencePiece vocab (fix for ixmon/atf-to-english#1).

T5's vocab maps š, ṣ, ṭ, ḫ, {, }, ʾ, ā ... to <unk>, so "šar" became "ar" and Ūta-napišti became "ta-napiti".
encode(): every char the tokenizer cannot round-trip becomes an ASCII escape: NFD base letter + "&" + 2-letter
code per combining mark (š -> s&cv), else "&u" + 4 hex digits; a literal "&" becomes "&&".
decode() inverts it exactly. ATF input also gets subscript digits normalised to plain digits (ATF convention)."""
import re, unicodedata
MARKS = {'\u030c': 'cv', '\u0304': 'mc', '\u0302': 'cf', '\u0301': 'ac', '\u0300': 'gr', '\u0323': 'db',
         '\u032e': 'bb', '\u0308': 'um', '\u0303': 'td', '\u0307': 'da', '\u0327': 'ce', '\u0331': 'lb', '\u0306': 'br'}
SPECIAL = {'{': 'ob', '}': 'cb', 'ʾ': 'al', 'ʿ': 'ay'}
RMARKS = {v: k for k, v in MARKS.items()}
RMARKS.update({v: k for k, v in SPECIAL.items()})
SUB = str.maketrans('₀₁₂₃₄₅₆₇₈₉ₓ', '0123456789x')
SAFE = set(chr(i) for i in range(32, 127)) - set('{}^~`<\\&')  # ASCII the T5 vocab keeps verbatim
def _esc(ch):
    if ch in SAFE: return ch
    if ch == '&': return '&&'
    if ch in SPECIAL: return '&' + SPECIAL[ch]
    if ch in '\n\t': return ' '
    d = unicodedata.normalize('NFD', ch)
    if len(d) > 1 and d[0] in SAFE and all(m in MARKS for m in d[1:]):
        return d[0] + ''.join('&' + MARKS[m] for m in d[1:])
    return '&u%04x' % ord(ch) if ord(ch) < 0x10000 else '&U%06x' % ord(ch)
def encode(s, atf=False):
    s = unicodedata.normalize('NFC', s)
    if atf: s = s.translate(SUB)
    return ''.join(_esc(c) for c in s)
_RX = re.compile(r'&(&|u[0-9a-f]{4}|U[0-9a-f]{6}|[a-z]{2})')
def decode(s):
    def r(m):
        g = m.group(1)
        if g == '&': return '&'
        if len(g) > 2: return chr(int(g[1:], 16))
        return RMARKS.get(g, m.group(0))
    return unicodedata.normalize('NFC', _RX.sub(r, s))
