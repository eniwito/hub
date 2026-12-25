"""The cards the core itself puts up, as `hub show qN` reads them (core/views.entry): their qN is not a session's
permission.requested but the event that made the core ask —
- the hub bus: a letter held for the owner, a new hub, an invitation (core/busstate._card): core.bus_* with the card in it;
- a secret to another hub (core/bussecret.py): bus.secret_requested, answered by secret.send_answered;
- a secret a session asks the owner for (core/secretcard.py): secret.asked, answered by secret.saved;
- "make the folder a repository" (core/repocard.py): session.folder or session.parallel_set.
Any other event is a card only while a session holds it (or its record), so a card of a later kind is found while it is
open. A card's text carries names, never a secret's value: no value is in the events or in the state."""
from core import bussecret, i18n, journal, liaison, secretcard
from core.reducer import Rejected

REPO = ("session.folder", "session.parallel_set")


def of(state_dir, ev, state):
    """The event of a core's card as the question it is (a permission.requested with the card's text, the session that
    holds it and its request_id), or None — no card. Nobody holds it any more: its text is made again from the event
    where the event has it; for a repository card the text is gone, only its state is told."""
    state = state or {}
    name, held = _holder(state, f"q{ev['seq']}")
    known, rid, entity, given = _of_event(state_dir, ev, state)
    if held is None and not known:
        return None
    held = held or {}
    return {**ev, "type": "permission.requested", "entity": name or entity,
            "data": {"request_id": held.get("request_id") or rid, "tool": "AskUserQuestion", "interactive": True,
                     "input": held.get("input") or given or {}}}


def _holder(state, qid):
    """(the session, its ask or the record of the closed card) of qN; (None, None) — nobody holds it."""
    return next(((n, a) for n, s in (state.get("sessions") or {}).items()
                 for a in [*(s.get("asks") or []), *(s.get("answered") or [])] if a.get("id") == qid), (None, None))


def _of_event(state_dir, ev, state):
    """What the event says by itself: (whether it put up a card, its request_id, who holds such a card, its input)."""
    kind, data, seq, name = ev["type"], ev.get("data") or {}, ev["seq"], ev.get("entity")
    if kind.startswith("core.bus_"):   # a contact's card (core.bus_join, core.bus_link_used) is no question
        card = data.get("card")
        given = card.get("input") if isinstance(card, dict) else None
        return isinstance(given, dict), None, None, given
    if kind == "bus.secret_requested" and data.get("press") is not True:   # the owner's own press puts up no card
        return True, f"bus-o{seq}", liaison.NAME, _bus_secret(state, data)
    if kind == "secret.asked":
        return True, f"secret:{name}:{seq}", name, _asked_secret(state, name, data)
    if kind in REPO:   # most of these events ask nothing: only the owner's answer tells a card nobody holds
        rid = f"repo:{name}:{seq}"
        return journal.closing_of(state_dir, seq, rid) is not None, rid, name, None
    return False, None, None, None


def _bus_secret(state, data):
    parts = bussecret.parts_of(data)
    if parts is None:
        return None
    about = {"contact": data.get("contact"), "text": str(data.get("text") or ""),
             "secret": {"item": data.get("item"), "as": data.get("as"), "parts": parts}}
    # without the sessions: whose words the turn was on then is not known now
    st = {k: v for k, v in state.items() if k != "sessions"}
    return bussecret.form(i18n.state_lang(state) or i18n.SOURCE, st, about, data.get("sender"))["input"]


def _asked_secret(state, name, data):
    try:
        return secretcard.form(i18n.state_lang(state) or i18n.SOURCE, name, secretcard._clean(data))["input"]
    except Rejected:
        return None


def answer(got):
    """The answer in the fact that closed a card, as words; "" — the fact only says that it is answered (a value put in)."""
    data = got.get("data") or {}
    if got["type"] == "secret.send_answered":
        return i18n.t((bussecret.CARD_GIVE if data.get("pick") == bussecret.GIVE else bussecret.CARD_NO).key)
    if got["type"] != "permission.answered":
        return ""
    return "; ".join(f"{k} → {v}" for k, v in (data.get("answers") or {}).items()) or data.get("behavior") or ""
