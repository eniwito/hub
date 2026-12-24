"""`hub bus sessions [<word>…]`: whom the liaison may pass a message to (spec hubbus §5.5.1).

Without words — every live session, a short line each: the hub session first, then by name. The whole list always fits
into what Claude Code gives a model at once: a longer output of a command goes to a file with a 2 KB preview, and the
liaison reads no files, so it chose from the first few names. With words — the sessions that have any of them in the name
or in what the session does, the best match first, the lines in full, and the hub session."""
import math
import re

from core import busstate, i18n

LIMIT = 24_000   # bytes of the whole output: Claude Code's own threshold is 30,000 of them, not characters (measured on
                 # 2.1.309: 14,500 Cyrillic letters come whole, 16,000 go to a file)
LINE = 120       # characters of a line of the list without words
NAMES = 40       # the narrowest line tried before lines are left out


def rows(st):
    """[(name, what it does, in full and in one line, is it the hub session)], the hub session first."""
    out = []
    for name in busstate.liaison_sessions(st):   # who may be chosen is decided there
        sess = st["sessions"][name]
        hub = sess.get("kind") == "hub"
        about = " ".join((sess.get("about") or "").split())
        out.append((name, " · ".join(filter(None, ("hub session" if hub else "", about))) or "-", hub))
    return sorted(out, key=lambda r: (not r[2], r[0]))


def _line(name, about, width):
    """A line cut to width; the name is never cut."""
    line = f"{name} — {about}"
    if width is None or len(line) <= width:
        return line
    return line[:width - 1].rstrip() + "…" if width > len(name) + 5 else name   # no room for a word: no «…» on the name


def _size(line):
    return len(line.encode("utf-8", "replace")) + 1


def fitted(found, widths):
    """The lines at the first of the widths at which all of them fit into LIMIT; at none — as many as fit, and how many
    more there are."""
    for width in widths:
        lines = [_line(name, about, width) for name, about, _ in found]
        if sum(map(_size, lines)) <= LIMIT:
            return "\n".join(lines)
    size, kept = 0, []
    for line in lines:
        size += _size(line)
        if size > LIMIT - 200:   # room for the last line
            break
        kept.append(line)
    return "\n".join([*kept, i18n.t("cli.bus.sessions_more", count=len(lines) - len(kept))])


def _tokens(text):
    return re.findall(r"[^\W_]+", text.lower())


def _strength(word, tokens):
    """How well a word is found among those of a text: whole or as a beginning — 1, with another ending — less, in the
    middle of a word — the least. A short word only whole and light («a», «of» are everywhere); in a script without
    spaces — anywhere."""
    if word >= "\u2e80":   # Chinese, Japanese, Korean
        return 1.0 if any(word in t for t in tokens) else 0.0
    if len(word) < 4:
        return 0.25 if word in tokens else 0.0
    if any(t.startswith(word) for t in tokens):
        return 1.0
    stem = word if len(word) == 4 else word[:-1] if len(word) == 5 else word[:-2]
    if any(t.startswith(stem) for t in tokens):
        return 0.6
    return 0.3 if any(word in t for t in tokens) else 0.0


def search(found, words):
    """The rows with any of the words, the best first: a session named exactly so, then by the words found — a rare one
    weighs more than one half of the sessions have, one in the name more than the same in the text."""
    typed = " ".join(words).lower()
    words = list(dict.fromkeys(_tokens(typed)))
    score = [0.0] * len(found)
    texts = [(_tokens(name), _tokens(about)) for name, about, _ in found]
    for word in words:
        hits = [2 * _strength(word, name) + _strength(word, about) for name, about in texts]
        rarity = math.log(1 + len(found) / max(1, sum(map(bool, hits))))
        score = [s + h * rarity for s, h in zip(score, hits)]
    ranked = [(row[0].lower() in typed.split(), s, row) for row, s in zip(found, score) if s]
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
    if found:   # the hub session is always there: whom to choose when none of them fits
        rest = [] if hub is None or hub in found else [_line(*hub[:2], LINE)]
        return "\n".join([fitted(found, (None, *narrow)), *rest])
    said = " ".join(words)[:200]
    return i18n.t("cli.bus.sessions_no_match_hub", words=said, hub=hub[0]) if hub else \
        i18n.t("cli.bus.sessions_no_match", words=said)
