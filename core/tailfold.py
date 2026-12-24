"""The fold of the journal's tail for a reader that has just parsed the state file (journal.load_state): in place, the last
event too.

reducer.fold gives the last event a copy of the state, for its refusal is not known yet: hubd's core.rejected would be the
next line. That was 0.16 s of a 64 MB state in every `hub` command, and the refusal hardly ever came: hubd writes it in one
record with its event, whose first line says so (reducer.verdicts). A state just read is nobody else's: when the fold does
refuse the last event, the caller drops the state and reads the file again, for reducer.fold."""
from core import routes


def in_place(state, events, feeds=None):
    """reducer.fold(state, events, feeds) without the copy; None - the last event was refused by the fold itself: the state
    given and feeds may be half changed, the caller takes them anew."""
    from core import reducer   # it imports journal, which imports this module
    known = why = None
    for e, known in reducer.verdicts(events, "accepted"):
        if e["type"] == "core.snapshot" and (e.get("data") or {}).get("state"):
            state, why = reducer.restore(e, feeds), None
        else:
            state, _, why = routes.reduced(reducer.reduce, state, e, known, feeds)
    return state if why is None or known == "rejected" else None
