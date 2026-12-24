"""`hub bus sessions [<word>…]`: whom the liaison may pass a message to (spec hubbus §5.5.1).

Without words — every live session, a short line each: the hub session first, then by name. The whole list always fits
into what Claude Code gives a model at once: a longer output of a command goes to a file with a 2 KB preview, and the
liaison reads no files, so it chose from the first few names. With words — the sessions that have any of them in the name
or in what the session does, the most words first, the lines in full."""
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
    return line if width is None or len(line) <= width else line[:max(width - 1, len(name))].rstrip() + "…"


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


def _hits(word, text):
    """2 — the word is there, 1 — its beginning is (another ending of it), 0 — no. A short word only as a whole one:
    «a», «to» are inside of everything."""
    if len(word) < 4:
        return 2 if word in re.findall(r"\w+", text) else 0
    if word in text:
        return 2
    return 1 if len(word) > 5 and word[:-2] in text else 0


def search(found, words):
    """The rows with any of the words, the most of them first; a word of the name outweighs the same in the text."""
    words = list(dict.fromkeys(re.findall(r"\w+", " ".join(words).lower())))
    ranked = []
    for row in found:
        name, about = row[0].lower(), row[1].lower()
        hits = [(_hits(w, name), _hits(w, about)) for w in words]
        score = (sum(1 for h in hits if any(h)), sum(2 * n + a for n, a in hits))
        if score[0]:
            ranked.append((score, row))
    ranked.sort(key=lambda r: r[0], reverse=True)   # stable: equal ones stay as they were, the hub session first
    return [row for _, row in ranked]


def text(st, words=()):
    """What `hub bus sessions` prints."""
    everyone = rows(st)
    if not everyone:
        return i18n.t("cli.bus.sessions_none")
    narrow = range(LINE, NAMES - 1, -10)
    if not words:
        return fitted(everyone, narrow)
    found = search(everyone, words)
    if found:
        return fitted(found, (None, *narrow))
    hub = next((name for name, _, is_hub in everyone if is_hub), None)
    said = " ".join(words)[:200]
    return i18n.t("cli.bus.sessions_no_match_hub", words=said, hub=hub) if hub else \
        i18n.t("cli.bus.sessions_no_match", words=said)
