"""Value-normalised number scoring (vnorm_fixed) used for the Qwen3-4B LoRA reports.

Port of the fixed scorer: vnorm_fixed(hypothesis) = legacy hypothesis values
  UNION digit/fraction tokens of normalize_numbers.normalize(hyp)
  UNION spelled fractions the normalizer leaves alone ('half a mina', 'a third') -> a/b
  UNION 'N and (a) half' -> 1/2.
vref_fixed(reference) = digit/fraction tokens of the reference. A reference number counts as reproduced when it is
in the hypothesis value set (multiset of reference tokens, set of hypothesis values).
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
from normalize_numbers import normalize  # noqa: E402

# Legacy hypothesis word list (cardinals one..twelve and twenty, ordinals first..twentieth, fifteen).
WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
         "ten": 10, "eleven": 11, "twelve": 12, "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
         "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12,
         "thirteenth": 13, "fourteenth": 14, "fifteenth": 15, "sixteenth": 16, "seventeenth": 17,
         "eighteenth": 18, "nineteenth": 19, "twentieth": 20, "fifteen": 15, "twenty": 20}
GL2 = {"\u00bd": "1/2", "\u2153": "1/3", "\u2154": "2/3", "\u00bc": "1/4", "\u215a": "5/6", "\u00be": "3/4"}


def fold(s):
    for g, v in GL2.items():
        s = s.replace(g, " " + v + " ")
    return re.sub(r"(\d),(\d{3})(?!\d)", r"\1\2", s)


def vnorm_old(s):
    s = fold(s)
    t = set(re.findall(r"\d+/\d+|\d+", s))
    t |= {str(WORDS[w.lower()]) for w in re.findall(r"[A-Za-z]+", s) if w.lower() in WORDS}
    return t


def vref_fixed(s):
    return re.findall(r"\d+/\d+|\d+", fold(s))


DEN = {"half": 2, "halves": 2, "third": 3, "thirds": 3, "quarter": 4, "quarters": 4}
NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
FRAC = re.compile(r"(?<![A-Za-z-])(?:(a|one|two|three|four|five)[ -](half|halves|thirds|quarters)|(?:a|one)[ -](third|quarter)|(?<!and )(?<!and a )(half))(?![A-Za-z-])", re.I)
ANDHALF = re.compile(r"\b(\d+|[a-z]+)\s+and\s+(?:a\s+|one[- ])?half\b", re.I)


def vnorm_fixed(s):
    t = set(vnorm_old(s))
    t |= set(re.findall(r"\d+/\d+|\d+", fold(normalize(s))))
    for m in FRAC.finditer(s):
        if m.group(4):
            t.add("1/2")
        elif m.group(3):
            t.add("1/%d" % DEN[m.group(3).lower()])
        else:
            t.add("%d/%d" % (NUM[m.group(1).lower()], DEN[m.group(2).lower()]))
    if ANDHALF.search(s):
        t.add("1/2")
    return t


def number_score(hyps, refs):
    num = den = 0
    for h, x in zip(hyps, refs):
        vr = vref_fixed(x)
        den += len(vr)
        num += sum(t in vnorm_fixed(h) for t in vr)
    return {"pct": round(100 * num / max(1, den), 2), "hits": num, "ref_numbers": den}
