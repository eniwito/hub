"""`hub bus sessions [<word>…]`: whom the liaison may pass a message to (spec hubbus §5.5.1).

Without words — every live session, a short line each: the hub session first, then by name. The whole list always fits
into what Claude Code gives a model at once: a longer output of a command goes to a file with a 2 KB preview, and the
liaison reads no files, so it chose from the first few names. With words — the sessions that have any of them in the name
or in what the session does, the best match first, the lines in full, and the hub session."""
import math
import os
import re
import unicodedata

from core import busstate, i18n

LIMIT = 24_000   # bytes of the whole output: Claude Code's own threshold is 30,000 of them, not characters (measured on
                 # 2.1.309: 14,500 Cyrillic letters come whole, 16,000 go to a file)
LINE = 120       # characters of a line of the list without words
NAMES = 40       # the narrowest line tried before lines are left out


def rows(st):
    """[(name, what it does, in full and on one line, is it the hub session)], the hub session first."""
    out = []
    for name in busstate.liaison_sessions(st):   # who may be chosen is decided there
        sess = st["sessions"][name]
        out.append((name, " ".join((sess.get("about") or "").split()), sess.get("kind") == "hub"))
    return sorted(out, key=lambda r: (not r[2], r[0]))


def refusal(st, name):
    """Why a command does not ask the core to pass a message to this session, or None: a critic is asleep like the
    others, but it reads and answers nothing. Not a rule of the fold: a journal folds as it was lived."""
    return i18n.t("cli.bus.pass_critic", name=name) if ((st.get("sessions") or {}).get(name) or {}).get("critic") else None


def _line(row, width):
    """A line cut to width; the name is never cut."""
    name, about, hub = row
    line = f"{name} — " + (" · ".join(filter(None, ("hub session" if hub else "", about))) or "-")
    if width is None or len(line) <= width:
        return line
    return line[:width - 1].rstrip() + "…" if width > len(name) + 5 else name   # no room for a word: no «…» on the name


def _size(line):
    return len(line.encode("utf-8", "replace")) + 1


def fitted(found, widths):
    """The lines at the first of the widths at which all of them fit into LIMIT; at none — as many as fit, and how many
    more there are."""
    for width in widths:
        lines = [_line(row, width) for row in found]
        if sum(map(_size, lines)) <= LIMIT:
            return "\n".join(lines)
    size, kept = 0, []
    for line in lines:
        size += _size(line)
        if size > LIMIT - 200:   # room for the last line
            break
        kept.append(line)
    return "\n".join([*kept, i18n.t("cli.bus.sessions_more", count=len(lines) - len(kept))])


def _in_word(sign):
    """A vowel sign of an Indic script is part of its word, though not a letter to `re`; the one that colours an emoji
    is not."""
    return unicodedata.category(sign) in ("Mn", "Mc") and not 0xfe00 <= ord(sign) <= 0xfe0f


def _tokens(text):
    text = unicodedata.normalize("NFC", text.lower())
    return re.sub(r"[\W_]", lambda m: m[0] if _in_word(m[0]) else " ", text).split()


def _dense(word):
    """Of a script with no spaces between words (Chinese, Japanese, Thai), or with the endings glued on (Korean)."""
    return word >= "\u2e80" or 0xe00 <= ord(word[0]) < 0xf00


def _sought(typed):
    """The words to look for, each once. A run of a dense script — by its pairs of letters: a whole phrase of a letter
    stands in no other text as it is."""
    words = []
    for word in _tokens(typed):
        words += [word[i:i + 2] for i in range(len(word) - 1)] if _dense(word) and len(word) > 2 else [word]
    return list(dict.fromkeys(words))


def _same_word(a, b):
    """The same word with other endings: «prices» and «pricing», but not «contact» and «contract», «with» and
    «without»."""
    shorter, longer = sorted((len(a), len(b)))
    common = len(os.path.commonprefix((a, b)))
    return common >= max(4, shorter - 2) and (shorter > 5 or longer - shorter <= 2)


def _strength(word, tokens):
    """How well a word is found among those of a text: whole or as a beginning — 1, with another ending — less, in the
    middle of a word — the least. A short word only whole and light («a», «of» are everywhere), and one of four or five
    letters lighter than a long one («with», «from»): the matter of a letter is in its long words."""
    if _dense(word):   # hiragana alone is mostly the grammar of a phrase
        weight = 0.1 if all(0x3040 <= ord(c) < 0x30a0 for c in word) else 1.0
        return weight if any(word in t for t in tokens) else 0.0
    if len(word) < 4:
        return 0.25 if word in tokens else 0.0
    weight = min(1.0, (len(word) - 1) / 6)
    if any(t.startswith(word) for t in tokens):
        return weight
    if any(_same_word(word, t) for t in tokens):
        return 0.6 * weight
    return 0.3 * weight if any(word in t for t in tokens) else 0.0


def search(found, words):
    """The rows with any of the words, the best first: by the words found — a rare one weighs more than one half of the
    sessions have, one in the name more than the same in the text, the whole name more yet. A name typed alone, or one that is no
    ordinary word («api-dev») — that session first."""
    typed = " ".join(words).lower().strip()
    score = [0.0] * len(found)
    texts = [(_tokens(name), _tokens(about)) for name, about, _ in found]
    for word in _sought(typed):
        hits = [2 * _strength(word, name) + _strength(word, about) + 1.5 * (name == [word]) for name, about in texts]
        rarity = math.log(1 + len(found) / max(1, sum(map(bool, hits))))
        score = [s + h * rarity for s, h in zip(score, hits)]
    named = {typed, *(w for w in typed.split() if not w.isalpha())}
    ranked = [(row[0].lower() in named, s, row) for row, s in zip(found, score) if s]
    ranked.sort(key=lambda r: r[:2], reverse=True)   # stable: equal ones stay as they were, the hub session first
    return [row for _, _, row in ranked]


def text(st, words=()):
    """What `hub bus sessions` prints."""
    everyone = rows(st)
    if not everyone:
        return i18n.t("cli.bus.sessions_none")
    narrow = range(LINE, NAMES - 1, -10)
    if not words:
        return fitted(everyone, narrow)
    found = search(everyone, words)
    hub = next((row for row in everyone if row[2]), None)
    if found:
        out = fitted(found, (None, *narrow))
        if hub and not any(line == hub[0] or line.startswith(f"{hub[0]} — ") for line in out.splitlines()):
            out += "\n" + _line(hub, LINE)   # always there: whom to choose when none of them fits
        return out
    said = " ".join(words)[:200]
    return i18n.t("cli.bus.sessions_no_match_hub", words=said, hub=hub[0]) if hub else \
        i18n.t("cli.bus.sessions_no_match", words=said)
