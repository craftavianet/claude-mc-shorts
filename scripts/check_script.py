#!/usr/bin/env python3
"""Proofread a Shorts voice-over script.

Usage: python3 check_script.py script.txt [--lang tr|en] [--wps 2.2] [--max-seconds 70]

The script is plain text. One sentence per line is best; prose is split on . ! ?
Prints FAIL / WARN lines and a summary. Exit code 1 if anything FAILs, else 0.
--lang: the script's language, tr (default, as in tools/edit.py) or en. It picks the word lists and the voice's pace
(Turkish words are longer: about 2.2 a second, English 4.0). Turkish also prints the claims: every number and every
"en / hiç / sadece" in the script, so each gets its source in 2-facts.md. The list is a reminder, it can't judge truth.
Standard library only.
"""
import argparse
import re
import sys
from collections import Counter

CRUTCH = {"but", "so", "now", "secretly", "actually", "just", "really", "basically", "literally"}
HEDGES = ["might", "maybe", "perhaps", "probably", "we don't know", "i think", "i guess", "kind of", "sort of",
          "possibly", "could be"]
STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "it", "is", "you", "your", "that", "this", "for", "with",
    "at", "be", "as", "if", "its", "it's", "are", "was", "by", "from", "they", "them", "their", "he", "she", "his",
    "her", "into", "out", "up", "one", "not", "no", "can", "will", "all", "every", "then", "than", "what", "when",
    "so", "but", "do", "does", "has", "have", "get", "gets", "i", "we", "my", "me", "there", "just",
}
ROMAN = re.compile(r"\b(?:II|III|IV|V|VI|VII|VIII|IX|X)\b")
GREETING = re.compile(r"^(hey|hi|hello|what's up|welcome|today|in this video)\b", re.I)

# ------------------------------------------------------------------ Turkish
TR_CRUTCH = {"ama", "peki", "şimdi", "işte", "aslında", "yani", "gerçekten", "resmen", "cidden"}
TR_OPENERS = {"ama", "peki", "şimdi"}          # fine as a turn, so only counted at the start of sentences
TR_HEDGES = ["belki", "galiba", "sanırım", "herhalde", "muhtemelen", "büyük ihtimalle", "bilmiyoruz", "emin değil", "zannedersem"]
TR_SOFT = ["olabilir", "sanki", "bence"]        # often a hedge, sometimes right ("en fazla üç kişi olabilir")
TR_STOP = {
    "ve", "ile", "bir", "bu", "şu", "da", "de", "ki", "mi", "mı", "mu", "mü", "için", "gibi", "daha", "en", "çok", "ne", "her",
    "ama", "ya", "hem", "var", "yok", "kadar", "ben", "sen", "seni", "senin", "onu", "onun", "biri", "diye", "bile", "sonra",
    "önce", "olarak", "olan", "olur", "oldu", "ise", "değil", "hiç", "tam", "tek", "iki", "üç", "dört", "beş", "altı", "yedi",
    "sekiz", "dokuz", "yirmi", "otuz", "kırk", "elli", "yüz", "yüzde", "bin", "can", "canı",
}
TR_GREETING = re.compile(r"^(merhaba|selam|herkese|arkadaşlar|sevgili|hoş ?geldin|bugün|bu videoda|bu video)")
TR_ASK = re.compile(r"\b(abone ol|beğen(in|meyi|iyi)?\b|like at|takip et|zile bas|kanala)")
TR_NUM = re.compile(r"(sıfır|iki|üç|dörd|dört|beş|altı|yedi|sekiz|dokuz|yirmi|otuz|kırk|elli|altmış|yetmiş|seksen|doksan|bin|milyon|milyar|"
                    r"buçuk|yarım|yarı|çeyrek)(n?c[ıiuü]|[ıiuü]nc[ıiuü]|ş?[ae]r|s?[ıiuü](n[ıiuü]n?)?|y?[ae]|[dt][ae]n?)?|on|onar|onuncu|yüz|yüzde|\d.*")
TR_STRONG = {"en", "hiç", "hiçbir", "asla", "tek", "kimse", "her", "sadece", "yalnızca", "tamamen", "hep", "daima", "hepsi", "ilk", "tam", "rekor"}


def tr_lower(s):
    """Lower case the Turkish way: İ -> i, I -> ı (Python's own lower() gets both wrong)."""
    return s.replace("İ", "i").replace("I", "ı").lower()


def tr_words(s):
    return re.findall(r"[^\W_](?:[\w'’,.%-]*\w)?", s)


def tr_norm(w):
    """A word without its case, and without the ending after an apostrophe: ravager'ın = ravager."""
    return re.sub(r"[^\w]|_", "", re.split(r"['’]", tr_lower(w))[0])


def check_tr(sents, wps, max_seconds):
    fails, warns, claims = [], [], []
    total = sum(len(tr_words(s)) for s in sents)
    secs = total / wps

    hook = sents[0]
    said = [tr_norm(w) for w in tr_words(hook)]
    if TR_GREETING.search(tr_lower(hook)):
        fails.append(f'hook opens with a greeting/intro: "{hook}"')
    if len(said) > 10:
        warns.append(f"hook is {len(said)} words (~{len(said) / wps:.0f} s); the shocking part should land in the first 3 s")
    if "?" not in hook and not any(TR_NUM.fullmatch(w) or w in TR_STRONG or re.match(r"gizli|sır(rı|lar|dır|$)|imkansız|imkânsız|yanlış|neden|nasıl", w) for w in said):
        warns.append("hook has no number, no question and no strong claim word; is there a curiosity gap?")

    openers = [tr_norm(tr_words(s)[0]) if tr_words(s) else "" for s in sents]
    for i in range(1, len(sents)):
        if openers[i] and openers[i] == openers[i - 1]:
            fails.append(f'sentences {i} and {i + 1} both start with "{openers[i]}"')
    for w, n in Counter(o for o in openers if o in TR_CRUTCH).items():
        if n > 2:
            fails.append(f'"{w}" opens {n} sentences (max 2)')
    every = [tr_norm(w) for s in sents for w in tr_words(s)]
    for w in sorted(TR_CRUTCH - TR_OPENERS):
        if every.count(w) > 2:
            warns.append(f'crutch word "{w}" used {every.count(w)} times')

    for i, s in enumerate(sents, 1):
        ws, low = [tr_norm(w) for w in tr_words(s)], " " + tr_lower(s) + " "
        # a doubled word is Turkish for "one by one" (tek tek, yavaş yavaş), not a repeat
        c = Counter(w for a, w in zip([""] + ws, ws) if w != a and w not in TR_STOP and len(w) > 2 and not w.isdigit())
        for w, n in c.items():
            if n > 1:
                warns.append(f'sentence {i} repeats "{w}": "{s}"')
        for h in TR_HEDGES + TR_SOFT:
            if re.search(r"\b" + h + r"\b", low):
                (fails if h in TR_HEDGES else warns).append(f'sentence {i} hedges ("{h}"): "{s}"')
        if TR_ASK.search(low):
            warns.append(f'sentence {i} asks for a subscribe or like; end on the twist or punchline instead: "{s}"')
        if ROMAN.search(s):
            warns.append(f'sentence {i} has a Roman numeral; spell it out for the voice ("Servet Üç"): "{s}"')
        if re.search(r"\d|%|\b(sn|dk|km|cm|vb|vs)\b", low):
            warns.append(f'sentence {i} has digits or a short form; write it the way it\'s spoken ("yüzde seksen"): "{s}"')
        if len(ws) > 16:
            warns.append(f"sentence {i} is {len(ws)} words; split it")
        found = [w for w in ws if w in TR_STRONG or TR_NUM.fullmatch(w)]
        if found:
            claims.append((i, found, s))

    if secs > max_seconds:
        fails.append(f"{secs:.0f} s at {wps} words/s is over the {max_seconds:.0f} s limit")
    return total, secs, fails, warns, claims


def sentences(text):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if len(lines) > 1:
        out = []
        for l in lines:
            parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", l) if p.strip()]
            out.extend(parts)
        return out
    return [p.strip() for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p.strip()]


def words(s):
    return re.findall(r"[A-Za-z0-9][A-Za-z0-9',.%-]*", s)


def norm(w):
    return re.sub(r"[^a-z0-9']", "", w.lower())


def summary(sents, total, secs, wps, fails, warns):
    for f in fails:
        print("FAIL", f)
    for w in warns:
        print("WARN", w)
    print(f"\n{len(sents)} sentences, {total} words, ~{secs:.1f} s at {wps} words/s. "
          f"{len(fails)} FAIL, {len(warns)} WARN.")
    return 1 if fails else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--lang", choices=("tr", "en"), default="tr", help="language of the script (default tr)")
    ap.add_argument("--wps", type=float, help="voice pace in words per second (default 2.2 for tr, 4.0 for en)")
    ap.add_argument("--max-seconds", type=float, default=70.0)
    a = ap.parse_args()
    a.wps = a.wps or (4.0 if a.lang == "en" else 2.2)
    if hasattr(sys.stdout, "reconfigure"):       # Windows prints in an old code page that lacks some letters
        sys.stdout.reconfigure(encoding="utf-8")

    text = open(a.file, encoding="utf-8").read()
    sents = sentences(text)
    if not sents:
        print("FAIL empty script")
        return 1
    if a.lang == "tr":
        total, secs, fails, warns, claims = check_tr(sents, a.wps, a.max_seconds)
        if claims:
            print(f"Claims to source ({len(claims)} sentences):")
            for i, found, s in claims:
                print(f'  {i}. [{", ".join(found)}] {s}')
            print()
        return summary(sents, total, secs, a.wps, fails, warns)
    fails, warns = [], []

    total = sum(len(words(s)) for s in sents)
    secs = total / a.wps

    # Hook
    hook = sents[0]
    hw = len(words(hook))
    if GREETING.search(hook):
        fails.append(f'hook opens with a greeting/intro: "{hook}"')
    if hw > 16:
        warns.append(f"hook is {hw} words; the shocking part should land in the first ~12")
    spelled = r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|hundred|thousand|million|billion|half|double|twice)\b"
    if not re.search(r"\d|never|always|secretly|only|every|nobody|zero|impossible|perfect|rarest|hardest|fastest|exactly", hook, re.I) \
            and not re.search(spelled, hook, re.I):
        warns.append("hook has no number and no strong claim word; is there a curiosity gap?")

    # Openers
    openers = [norm(words(s)[0]) if words(s) else "" for s in sents]
    for i in range(1, len(sents)):
        if openers[i] and openers[i] == openers[i - 1]:
            fails.append(f'sentences {i} and {i+1} both start with "{openers[i]}"')
    crutch_counts = Counter(o for o in openers if o in CRUTCH)
    for w, n in crutch_counts.items():
        if n > 2:
            fails.append(f'"{w}" opens {n} sentences (max 2)')
    all_words = [norm(w) for s in sents for w in words(s)]
    for w in CRUTCH - {"but", "so", "now"}:
        n = all_words.count(w)
        if n > 2:
            warns.append(f'crutch word "{w}" used {n} times')

    # Repeats inside a sentence, hedges, numerals, long sentences
    for i, s in enumerate(sents, 1):
        ws = [norm(w) for w in words(s)]
        c = Counter(w for w in ws if w and w not in STOP and len(w) > 2 and not w.isdigit())
        for w, n in c.items():
            if n > 1:
                warns.append(f'sentence {i} repeats "{w}": "{s}"')
        low = " " + s.lower() + " "
        for h in HEDGES:
            if re.search(r"\b" + re.escape(h) + r"\b", low):
                fails.append(f'sentence {i} hedges ("{h}"): "{s}"')
        if ROMAN.search(s):
            warns.append(f'sentence {i} has a Roman numeral; spell it out for the voice ("Fortune Three"): "{s}"')
        if len(ws) > 22:
            warns.append(f"sentence {i} is {len(ws)} words; split it")

    if secs > a.max_seconds:
        fails.append(f"{secs:.0f} s at {a.wps} words/s is over the {a.max_seconds:.0f} s limit")
    if sents[-1].lower().rstrip(".!") in {"subscribe", "like and subscribe"} or re.search(r"\bsubscribe\b", sents[-1], re.I):
        warns.append("the ending asks for a subscribe; end on the twist or punchline instead")

    return summary(sents, total, secs, a.wps, fails, warns)


if __name__ == "__main__":
    sys.exit(main())
