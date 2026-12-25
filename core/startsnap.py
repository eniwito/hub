"""Whether a start after a crash needs a state snapshot of its own (Hub.start).

After an unclean stop the journal's readers (the page, the bot, the watchdog) would fold the events since the last
snapshot by the code of now, and the core folded them by the code of then: hubd writes its state as a snapshot for them.
When the last snapshot and everything after it are of this very code, the readers get the same state without one. A
snapshot is the whole state, tens of MB: a hubd that crashed soon after every start wrote one more each time, the
rotation threshold (Hub.too_big) took them for growth, and every second start moved the journal to the archive with
nothing new in it, until the disk was full.

The code that folded is written with the fact: a "code" field of hubd's snapshots and of core.started. A core without
the field between them (an update, a rollback) is another code: the snapshot is written, as before."""
import functools
import re

_CODE = re.compile(rb'"code":"([0-9a-f]+)"')
_HEAD = 400   # of a snapshot's line: its fields before the state (tens of MB)


@functools.lru_cache(maxsize=None)
def mark():
    """{"code": the fold's code this process runs}, asked for first when hubd starts; {} — its sources cannot be read."""
    from core import reader_cache
    try:
        return {"code": reader_cache.code_signature()[:16]}
    except OSError:
        return {}


def covered(path, code):
    """Whether the journal's last snapshot, and every core started after it, is of this code (mark())."""
    mine, same = code.get("code", "").encode(), False
    if not mine:
        return False
    with open(path, "rb") as f:
        for line in f:
            head = line[:200]
            if b'"type":"core.snapshot"' in head:
                same = _of(line[:_HEAD].split(b'"state":')[0]) == mine
            elif same and b'"type":"core.started"' in head:
                same = _of(line) == mine
    return same


def _of(line):
    found = _CODE.search(line)
    return found and found[1]
