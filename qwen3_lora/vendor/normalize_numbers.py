#!/usr/bin/env python3
"""normalize_numbers.py - deterministic, conservative normalizer for the ENGLISH side of ATF->English pairs (numnorm-20261215).

Goal: write quantities ONE way: cardinal number words -> digits, fractions -> slash form (1/2, 2/3, 5/6; mixed numbers 'N a/b').
Ordinals are NEVER touched ('first', '3rd', 'twenty-fourth' stay as written; standing rule). Source ATF is never touched.
Pure function normalize(text) -> text; idempotent; no randomness; no I/O. Rules (R*) and what is deliberately left alone (L*):

 R1 vulgar-fraction glyphs -> slash: '1/2' ; '7½' / '4 ½' -> '7 1/2' / '4 1/2' ; ⅓ ⅔ ¼ ¾ ⅕ ⅖ ⅗ ⅘ ⅙ ⅚ ⅛ ⅜ ⅝ ⅞ ⅐ ⅑ ⅒.
 R2 spelled fractions: hyphenated 'one-half' 'one-third' 'one-eighth' (numerator one + singular denominator), 'two-thirds' 'three-quarters'
    'five-sixths' (numerator 2-9 + plural denominator); spaced 'two thirds' (plural, numerator 2-9, not 'quarters') and 'one third/one half'
    (not before time/day/year/... where it is an ordinal). 'one-and-a-half' -> 1 1/2.
 R3 mixed numbers: '<N> and a half|one-half|two-thirds ...' -> '<N> 1/2', only when a unit/measure word follows ('seven and half minas').
 R4 cardinals 2..99 (words incl. 'twenty-five'), hundreds/thousands built from a multiplier ('six hundred', 'one thousand six hundred and sixteen'
    -> 1,616; thousands use a comma = the dominant style of the corpus), at lower case or at sentence start.
 R5 'one' converts ONLY: before a measure/currency/time unit ('one shekel', 'one year', 'one cubit'), inside 'one hundred' / 'twenty-one',
    before 'or|to <number word>' ('one or two shekels' -> '1 or 2 shekels'), before an 'and a half' mixed number.
 Left alone (L): ordinals; 'half' / 'a half' / 'a third' / 'a quarter' / 'half a mina'; bare 'hundred' / 'thousand' / 'hundreds'; 'a hundred', 'a thousand';
    'one' as pronoun or determiner ('the one who', 'one of', 'no one', 'someone', 'anyone', 'one another', 'one by one', 'one day' unless after within|for|than|per|every);
    capitalised number words in mid-sentence (names/titles: 'the Seven Sages'); hyphen compounds with a non-number word ('heals-a-thousand-plant', 'commander-of-fifty',
    'twenty-fourth', 'ten-fold') except a small unit whitelist ('three-year-old', 'ten-day', 'five-cubit'); number words inside quotation marks (lexical mentions);
    spaced 'N quarters' stays a cardinal ('four quarters' -> '4 quarters'); ambiguous spans that do not parse as one number ('five six') are left unchanged;
    existing digits are never rewritten (except R1/R3).
"""
import re, sys

UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine".split())}
TEENS = {w: 10 + i for i, w in enumerate("ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
SMALL = {k: v for k, v in {**UNITS, **TEENS, **TENS}.items() if k != "zero"}
NUMWORDS = set(SMALL) | {"hundred", "thousand"}
GLYPH = {"½": (1, 2), "⅓": (1, 3), "⅔": (2, 3), "¼": (1, 4), "¾": (3, 4), "⅕": (1, 5), "⅖": (2, 5), "⅗": (3, 5), "⅘": (4, 5),
         "⅙": (1, 6), "⅚": (5, 6), "⅐": (1, 7), "⅛": (1, 8), "⅜": (3, 8), "⅝": (5, 8), "⅞": (7, 8), "⅑": (1, 9), "⅒": (1, 10)}
DEN = {"half": 2, "halves": 2, "third": 3, "thirds": 3, "quarter": 4, "quarters": 4, "fourth": 4, "fourths": 4, "fifth": 5, "fifths": 5,
       "sixth": 6, "sixths": 6, "seventh": 7, "sevenths": 7, "eighth": 8, "eighths": 8, "ninth": 9, "ninths": 9, "tenth": 10, "tenths": 10,
       "twelfth": 12, "twelfths": 12}
NUM2_9 = {k: v for k, v in UNITS.items() if 2 <= v <= 9}
MEASURE = ("mina minas shekel shekels talent talents seah seahs homer homers cubit cubits gur kor kors sila silas qa qû qu sūtu ban ban2 finger fingers foot feet "
           "league leagues rod rods nindanu sar iku ikus ikû bur mile miles inch inches yard yards liter liters litre litres measure measures unit units "
           "year years month months week weeks hour hours double-hour double-hours barrel barrels jar jars sheep ox oxen donkey donkeys").split()
MEASURE_ONE = set(MEASURE) - {"sheep", "ox", "oxen", "donkey", "donkeys", "jar", "jars"}   # 'one' is converted before measures only
FRAC_NOUN_UNITS = set(MEASURE) | {"day", "days", "of", "the"}
ORD_BLOCK = set("time times day days year years month months regnal campaign tablet line row gate place watch part".split())
HYPH_OK = {"year", "years", "day", "days", "month", "months", "week", "weeks", "hour", "cubit", "cubits", "shekel", "mina", "foot", "league", "rod", "seah", "homer", "gur",
           "inch", "yard", "mile", "liter", "litre", "finger", "old"}
SENT_START = set(".!?:;\"“”‘(–—…")
WORD = r"[^\W\d_]+(?:[’'][^\W\d_]+)?"

def _prev_nonspace(s, i):
    j = i - 1
    while j >= 0 and s[j] == " ": j -= 1
    return j, (s[j] if j >= 0 else "")

def _sentence_start(s, i):
    j, c = _prev_nonspace(s, i)
    return j < 0 or c in SENT_START or c == "\n"

def _hyphen_ctx_ok(s, a, b):
    """span [a,b) must not be glued by a hyphen to a non-number word (names, ordinals, compounds); small unit whitelist after."""
    if a >= 2 and s[a - 1] == "-" and s[a - 2].isalnum(): return False
    if a >= 1 and s[a - 1] in "’'" and a >= 2 and s[a - 2].isalpha(): return False
    if b < len(s) and s[b] == "-":
        m = re.match(r"-([^\W\d_]+)(-old)?", s[b:])
        if m and m.group(1).lower() not in HYPH_OK: return False
    if b < len(s) and s[b].isalpha(): return False
    if a >= 1 and (s[a - 1].isalpha() or s[a - 1].isdigit()): return False
    return True

def _quoted(s, a, b):
    return a >= 1 and b < len(s) and s[a - 1] in "\"“'‘" and s[b] in "\"”'’"

def _next_word(s, b):
    m = re.match(r"[\s,]*([^\W\d_]+(?:-[^\W\d_]+)?)", s[b:])
    return m.group(1).lower() if m else ""

def _parse_cardinal(words):
    """words: list of lower-case number words (hyphen/space split, 'and' removed). Returns int or None if not exactly one valid number."""
    total = 0; cur = 0; seen_h = seen_t = False; last = None; i = 0
    for w in words:
        if w in SMALL:
            v = SMALL[w]
            if cur and last is not None and not (last == "tens" and v < 10 and cur % 10 == 0 and False):
                # allowed continuations of the sub-1000 chunk: after 'hundred' anything; after a tens-word a unit (twenty five)
                if last == "hundred": pass
                elif last == "tens" and v < 10: pass
                else: return None
            cur += v; last = "tens" if (v >= 20 and v % 10 == 0) else "small"
        elif w == "hundred":
            if last not in ("small", "tens") or cur == 0 or cur >= 100 or seen_h: return None
            cur *= 100; seen_h = True; last = "hundred"
        elif w == "thousand":
            if cur == 0 or last is None or seen_t: return None
            total += cur * 1000; cur = 0; seen_t = True; seen_h = False; last = "thousand"
        else: return None
    return total + cur

def _fmt(n):
    return f"{n:,}" if n >= 1000 else str(n)

CAND = re.compile(r"(?<![\w’'])(?:(?:" + "|".join(sorted(NUMWORDS, key=len, reverse=True)) + r")(?![\w])(?:(?:[ -]| and )(?=(?:" + "|".join(sorted(NUMWORDS, key=len, reverse=True)) + r")(?![\w])))?)+", re.I)

def _cardinals(s, stats):
    out = []; pos = 0
    for m in CAND.finditer(s):
        a, b = m.start(), m.end(); span = m.group(0)
        b2 = b
        while b2 > a and span[b2 - a - 1] in " -": b2 -= 1
        span = s[a:b2]; b = b2
        toks = [t for t in re.split(r"[ -]+", span) if t]
        if not toks: continue
        low = [t.lower() for t in toks]
        # 'and' only legal after hundred/thousand
        words = []; bad = False
        for k, t in enumerate(low):
            if t == "and":
                if k == 0 or low[k - 1] not in ("hundred", "thousand"): bad = True
            else: words.append(t)
        if bad: continue
        # an 'and' inside the span was matched only as ' and ' + number word; ok
        val = _parse_cardinal(words)
        if val is None: continue
        if len(words) == 1 and words[0] in ("hundred", "thousand"): continue
        if not _hyphen_ctx_ok(s, a, b): continue
        if _quoted(s, a, b): continue
        if a >= 2 and s[a - 1] in "[]()<>⸢⸣" and s[a - 2].isalpha(): continue          # word broken by a damage bracket ('writ[ten]')
        if b + 1 < len(s) and s[b] in "[]()<>⸢⸣" and s[b + 1].isalpha(): continue
        pj, pc = _prev_nonspace(s, a)
        if (pc.isdigit() and val >= 10) or (pc == "(" and pj >= 1 and s[:pj].rstrip()[-1:].isdigit() and val >= 10): continue   # sexagesimal place values ('1 sixty')
        if re.search(r"(?<![A-Za-z])(commanders?|chiefs?|captains?|overseers?|masters?|leaders?|heads?|officers?|foremen|supervisors?)[- ]?(of|over)[ -]$", s[max(0, a - 24):a], re.I): continue   # titles ('commander of ten')
        first = span[0]
        if first.isupper():
            if not _sentence_start(s, a): continue
            if span.isupper() and len(span) > 3: continue
        if re.search(r"[A-Z]", span[1:]) and not span.isupper(): continue
        nxt = _next_word(s, b)
        if nxt in ("thousands", "hundreds", "millions", "fold"): continue
        tail = s[b:b + 12]
        # trailing 'and [' / 'and N' after a hundred/thousand tail: partial number -> leave
        if words[-1] in ("hundred", "thousand") and re.match(r"\s+and\s+(\[|\d|x\b|N\b)", tail): continue
        if words == ["one"]:
            ok = nxt in MEASURE_ONE
            if nxt in ("day", "days"):
                pj, _ = _prev_nonspace(s, a); pw = re.findall(r"[^\W\d_]+", s[max(0, a - 12):a].lower())
                ok = bool(pw) and pw[-1] in ("within", "for", "than", "per", "every")
            if re.match(r"\s+(or|to)\s+(" + "|".join(SMALL) + r")\b", s[b:b + 14], re.I): ok = True
            if re.match(r"\s+and\s+(?:a\s+|one[- ])?half\s+(?:" + "|".join(sorted(MEASURE, key=len, reverse=True)) + r")\b", s[b:b + 40], re.I): ok = True
            if not ok: continue
        if "_log" in stats: stats["_log"].append((span, nxt, s[max(0, a - 30):a], _fmt(val), s[b:b + 25]))
        out.append((a, b, _fmt(val)))
    res = []; last = 0
    for a, b, r in out:
        res.append(s[last:a]); res.append(r); last = b; stats["cardinal"] = stats.get("cardinal", 0) + 1
    res.append(s[last:])
    return "".join(res)

def _glyphs(s, stats):
    gl = "".join(GLYPH)
    def rep(m):
        stats["glyph"] = stats.get("glyph", 0) + 1
        n, d = GLYPH[m.group(2)]
        return (m.group(1) + " " if m.group(1) else "") + f"{n}/{d}"
    return re.sub(r"(?:(\d+)\s?)?([" + gl + r"])", rep, s)

def _spelled_fractions(s, stats):
    nums = "|".join(NUM2_9); dens = "|".join(sorted(DEN, key=len, reverse=True))
    def ok_ctx(m):
        a, b = m.start(), m.end()
        if a >= 2 and s[a - 1] == "-" and s[a - 2].isalnum(): return False
        if a >= 1 and (s[a - 1].isalpha() or s[a - 1].isdigit()): return False
        if m.group(0)[0].isupper() and not _sentence_start(s, a): return False
        if b < len(s) and s[b].isalpha(): return False
        return True
    def rep_hyph(m):
        if not ok_ctx(m): return m.group(0)
        n = m.group(1).lower(); den = m.group(2).lower(); plural = den.endswith("s") and den != "halves" or den == "halves"
        if n == "one":
            if den.endswith("s"): return m.group(0)
            num = 1
        else:
            if not den.endswith("s") or den == "halves": return m.group(0)
            num = UNITS[n]
        stats["fraction"] = stats.get("fraction", 0) + 1
        return f"{num}/{DEN[den]}"
    s = re.sub(r"\b(one|" + nums + r")-(" + dens + r")\b", rep_hyph, s, flags=re.I)
    s = re.sub(r"(?<![\w-])one-and-a-half\b", lambda m: (stats.__setitem__("fraction", stats.get("fraction", 0) + 1) or "1 1/2"), s)
    def rep_sp(m):
        if not ok_ctx(m): return m.group(0)
        n = m.group(1).lower(); den = m.group(2).lower(); nxt = _next_word(s, m.end())
        if n == "one":
            if den.endswith("s") or den == "quarter" and False: return m.group(0)
            if nxt in ORD_BLOCK: return m.group(0)
            if den in ("half",) or den in DEN: num = 1
        else:
            if not den.endswith("s") or den in ("halves", "quarters"): return m.group(0)
            num = UNITS[n]
        stats["fraction"] = stats.get("fraction", 0) + 1
        return f"{num}/{DEN[den]}"
    s = re.sub(r"\b(one|" + nums + r") (" + dens + r")\b", rep_sp, s, flags=re.I)
    return s

def _mixed(s, stats):
    fr = r"(?:a |one[- ])?(half|\d/\d{1,2})"
    unit = "|".join(sorted(MEASURE, key=len, reverse=True))
    def rep(m):
        f = m.group(2)
        if f == "half": f = "1/2"
        stats["mixed"] = stats.get("mixed", 0) + 1
        return f"{m.group(1)} {f}"
    pat = r"(?<![\w/.,;-])(\d+)(?: and | ?\+ )" + fr + r"(?=\s+(?:" + unit + r")\b)"
    return re.sub(pat, rep, s)

def normalize(text, stats=None):
    st = {} if stats is None else stats
    s = _glyphs(text, st)
    s = _spelled_fractions(s, st)
    s = _cardinals(s, st)
    s = _mixed(s, st)
    return s

if __name__ == "__main__":
    for line in sys.stdin: print(normalize(line.rstrip("\n")))

