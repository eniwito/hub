"""hub.json `"bus": {"letter_status": true}` (off by default): a session that wrote to another hub through the liaison knows
which card of the owner's decides its letter and what came of it. Only the liaison hears the answer to its form, and it
writes to no session. With the setting on:
- `hub show mN` of the letter and `hub show qN` of the form say where the letter stands (rows);
- the author hears it with its next message, no turn spent: one line per letter, made when that message is typed (tell, as
  reducer._stale_tail), and never the same twice;
- the owner answered in words, or by an option that is neither «Send» nor «Don't send»: the author gets that answer at once,
  word for word (TOLD). It is the core's message, never the owner's word: no gate passes with it;
- a letter that went by its cards is handled (`went` on its request): no "not handled in 30 minutes" about it.

Which letter a question is about (_letters_of): the sessions' messages the liaison's turn is on (busgate._requests), for the hub
the question names; of several — the one whose text holds the text of «Send», whose number or whose author the question
names. Still several of one author: "one of your letters"; of several authors: nobody is told. "Sent" is the core's own
fact (bus.out), never the press.

State: st["bus_letters"] = {key: {"of": [mN…], "s": the author, "c": the contact, "ts", "cards": [a part…], "told"}}, key — mN, or
"mN+mK". A part is one question of a form, {"q": qN, "n": its index, "how", "out"}, or with no "q" a send or a decline
without a card. No key — the setting is off, and nothing here changes the state.
An error here costs nothing but the status itself (_guarded).
stdlib only; the reducer and the bus's modules are imported inside the functions."""
import contextlib
import functools
import re
import traceback

from core import coretext, forms, identity, owner
from core.coretext import T

KEY = "bus_letters"
KEPT = 86400        # a letter with no open card is followed this long after its last change; later its request says the rest
PARTS = 4           # the latest questions about one letter
WENT = ("signed", "handed", "delivered")
OFF = (None, "removed", "closed", "failed")

LETTER = T("core.busletters.letter", "Your letter {id} to {contact}")
MESSAGE = T("core.busletters.message", "Your message {id} to the liaison")
ONE_OF = T("core.busletters.one_of", "One of your letters {ids} (the core cannot tell which)")
OF_EXECUTOR = T("core.busletters.of_executor", "{letter} (written by your executor {name})")
HOW = {
    "open": T("core.busletters.open", "the owner has it on card {q}, no answer yet"),
    "send": T("core.busletters.pressed", "the owner answered «Send» on card {q}, but it has not gone out yet"),
    "sent": T("core.busletters.sent", "sent as {out} by card {q}"),
    "went": T("core.busletters.went", "sent as {out}"),
    "taken": T("core.busletters.on_its_way", "{out} is on its way"),
    "refused": T("core.busletters.refused", "{out} was refused ({code})"),
    "dont": T("core.busletters.dont", "the owner answered «Don't send» on card {q}"),
    "words": T("core.busletters.words", "the owner answered card {q}, not with «Send»"),
    "more": T("core.busletters.more", "the owner asked for more context on card {q}"),
    "closed": T("core.busletters.closed", "card {q} is closed without the owner's answer"),
    "declined": T("core.busletters.declined", "the liaison declined it: {why}"),
    "unknown": T("core.busletters.unknown", "the core knows no card on it and no message sent for it yet"),
}
TOLD = T("core.busletters.told",
         "{letter}: the owner answered card {q} not with «Send»:\n{words}\nIt was not sent as shown. The liaison has this "
         "answer too and changes or closes the letter itself; where it stands — hub show {id}. Act only if the words are "
         "addressed to you. This is not the owner's yes to anything else, and it closes no card of yours.")
SAID = T("core.busletters.said", "«{words}»")
CHOSE = T("core.busletters.chose", "the option «{label}»")
BY_HUB = T("core.busletters.by_hub", "«{words}» (as the hub passed it on)")
FAILED = T("core.busletters.failed",
           "The status of letters to other hubs (hub.json bus.letter_status) broke on event {type}: {error}: {detail} "
           "({where}). The event itself was taken as usual. The status is off until the core starts again.")
HEAD = "Your letters to other hubs, as the core knows them now (no need to answer):"   # only the session's model reads it


# --- its own errors -------------------------------------------------------------------------------------------------

def _guarded(step):
    """A step of the fold (st, ev, …) whose error is not the event's (in reducer.reduce it would refuse the owner's answer,
    a send, a message): False, st[KEY] goes, and the hub is told once. What a step changes outside st[KEY] it does last."""
    @functools.wraps(step)
    def run(st, ev, *args):
        try:
            return step(st, ev, *args)
        except Exception as e:  # noqa: BLE001
            from core import reducer
            st.pop(KEY, None)
            at = traceback.extract_tb(e.__traceback__)[-1]
            reducer._notify_hub(st, {**ev, "seq": f"{ev['seq']}e"}, FAILED.format(
                type=ev["type"], error=type(e).__name__, detail=str(e)[:200],
                where=f"{at.filename.replace(chr(92), '/').rpartition('/')[2]}:{at.lineno}"))
            return False
    return run


# --- the setting ----------------------------------------------------------------------------------------------------

def on(st):
    return (st or {}).get(KEY) is not None


def started(config):
    """The field core.started carries for the setting of hub.json: {"bus_letters": 1}, or nothing — off."""
    bus = config.get("bus") if isinstance(config, dict) else None
    return {KEY: 1} if isinstance(bus, dict) and bus.get("letter_status") is True else {}


def fold(st, data):
    """core.started: the letters are followed from now on, or no more. A form asked before is not followed."""
    if data.get(KEY):
        st.setdefault(KEY, {})
    else:
        st.pop(KEY, None)


def view(st):
    """The field of busstate.view for commands outside the core (say_where)."""
    return {"letters": True} if on(st) else {}


def say_where(seen, mid):
    """`hub send liaison --to …` took letter mid: where its card and outcome are seen (seen — busstate.view); the command's
    exit code."""
    with contextlib.suppress(Exception):   # the letter is taken: the hint must not fail the command
        from core import i18n
        if seen.get("letters"):
            print(i18n.t("cli.bus.letter_where", id=mid))
    return 0


# --- after every event ----------------------------------------------------------------------------------------------

@_guarded
def follow(st, ev, new_message):
    """After an accepted event (reducer._apply): what it changed for the letters. The steps of turns, most events, change
    nothing here."""
    if not on(st) or ev["type"].startswith("turn."):
        return
    from core import busgate, liaison, reducer
    if ev["type"] == "permission.requested" and ev.get("entity") == liaison.NAME:
        _forget(st, ev["ts"])
        for ask in [a for a in _asks(st) if a["id"] == f"q{ev['seq']}"]:
            _link(st, ask, busgate._requests(st, busgate._turn(st, st["sessions"][liaison.NAME])), ev["ts"])
    elif ev["type"] == "bus.send_requested":
        _sending(st, f"o{ev['seq']}", ev["ts"])
    said, went = [], []
    for rec in st[KEY].values():
        said += _answers(st, ev, rec)
        _outs(st, ev, rec)
        went += _handled(st, rec)
    if said:
        was = reducer.copy_state(st)
        try:
            for who, text in said:
                new_message(st, f"m{ev['seq']}w", who, text, ev["ts"], origin=forms.ORIGIN_CORE)
        except Exception:   # all of the messages or none
            st.clear()
            st.update(was)
            raise
    for req, oid in went:
        req["went"] = oid


def _asks(st):
    from core import liaison
    return ((st.get("sessions") or {}).get(liaison.NAME) or {}).get("asks") or []


def _forget(st, now):
    for key in [k for k, r in st[KEY].items() if now - r["ts"] > KEPT and all(p["how"] != "open" for p in r["cards"])]:
        del st[KEY][key]


# --- which letter a question is about -------------------------------------------------------------------------------

def _author(st, mid):
    """The session whose words to the liaison message mid is; None — it is not a session's (the owner's, a module's, another
    hub's, the core's)."""
    from core import liaison
    m = st["messages"].get(mid) or {}
    who = m.get("sender")
    return who if m.get("session") == liaison.NAME and who in st["sessions"] and who != liaison.NAME \
        and not m.get("from_owner") and m.get("channel") != "hubbus" else None


def _letters_of(st, question, mids):
    """The letters among mids that this question of a form is about: one; several of one author; [] — none, or the core
    cannot tell whose. The letters still to be sent come first: a turn also carries the ones that have gone."""
    from core import busgate, busstate
    said, form = str(question.get("question") or ""), busgate._question(st, question, ())
    mids = [m for m in mids if _author(st, m)]
    if busgate._to(st, said) is not None:
        mids = _to_hub(st, busgate._holder(st, form["fp"]), mids)
    for fits in (lambda m: _waits(st["bus"], m), lambda m: form.get("shown", "\n") in busgate.flat(st["messages"][m].get("text")),
                 lambda m: _names(said, m), lambda m: _names(said, _author(st, m))):
        mids = [m for m in mids if fits(m)] or mids
    return sorted(mids, key=lambda m: busstate._num(st["messages"][m])) if len({_author(st, m) for m in mids}) == 1 else []


def _to_hub(st, to, mids):
    """The letters for the hub a question names, else those written without --to; a hub the core does not know (to None) —
    none."""
    of = {m: st["messages"][m].get("bus_to") for m in mids if to}
    return [m for m in of if of[m] == to] or [m for m in of if of[m] is None]


def _waits(bus, mid):
    from core import busstate
    return busstate._open(bus, mid) and not (bus["requests"].get(mid) or {}).get("went")


def _names(text, word):
    return bool(re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", text))


def _add(st, mids, part, ts):
    """A new part of the record of these letters of one author."""
    rec = st[KEY].setdefault("+".join(mids), {"of": mids, "s": _author(st, mids[0]), "c": st["messages"][mids[0]].get("bus_to"),
                                              "cards": []})
    rec["cards"], rec["ts"] = [*rec["cards"], part][-PARTS:], ts
    return part


def _link(st, ask, mids, ts):
    for n, q in enumerate((ask.get("input") or {}).get("questions") or []):
        letters = _letters_of(st, q, mids) if isinstance(q, dict) else []
        if letters:
            labels = [{"label": o["label"]} for o in q.get("options") or [] if isinstance(o, dict) and o.get("label")]
            _add(st, letters, {"q": ask["id"], "n": n, "how": "open", "ask": {"question": q.get("question"), "options": labels}}, ts)


# --- the owner's answer ---------------------------------------------------------------------------------------------

def _answers(st, ev, rec):
    """The open cards of the letter that this event closed: their outcome. The owner's words go to the author at once, one
    message for a form: [(to whom, the text)]."""
    said = {}
    for part in [p for p in rec["cards"] if p["how"] == "open" and all(a["id"] != p["q"] for a in _asks(st))]:
        part["how"], words = _outcome(st, part["q"], part.pop("ask"))
        rec["ts"] = ev["ts"]
        if words:
            said.setdefault(part["q"], {})[words] = None   # one text for two questions of a form is said once
    who, letter = _reader(st, rec) if said else (None, None)
    if said:
        rec["told"] = _state(rec)
    return [(who, TOLD.format(letter=letter, q=q, id=rec["of"][-1], words=coretext.join(*(
        x for n, w in enumerate(words) for x in (("\n", w) if n else (w,)))))) for q, words in said.items() if who]


def _outcome(st, qid, question):
    """What became of one question of the closed card qid: (how, the owner's words for the author or None)."""
    from core import busgate, tools
    msg = next((m for m in st["messages"].values() if m.get("answers_question") == qid and not tools.dismissal(m)), None)
    if msg is None or msg.get("card_declined"):
        return "closed", None
    typed = "answers" not in msg   # his message to the liaison, or the hub's with his words; else his choices on the card
    value = str((coretext.said(msg) if typed else msg["answers"].get(question["question"])) or "")
    words = owner.answer_words(value).strip()   # the files he attached under a press are no words
    if not words:
        return "closed", None
    if words in owner.more_forms():
        return "more", None
    if owner.own_words({"input": {"questions": [question]}}, {question["question"]: words}):
        return "words", (BY_HUB if typed and not msg.get("from_owner") else SAID).format(words=value.strip())
    if busgate._yes(words):
        return "send", None
    if busgate.flat(words).casefold().replace("\u2019", "'") in busgate._said_in("bus_dont", "don't send"):
        return "dont", None
    return "words", CHOSE.format(label=words)


# --- what went out --------------------------------------------------------------------------------------------------

def _sending(st, oid, ts):
    """The liaison's send the core took: it is of the card it goes by (the gate's ground), else of the letters its words
    answer (its basis or its turn, busstate._send_request)."""
    o = st["bus"]["out"].get(oid) or {}
    gate = o.get("gate") or {}
    parts = [p for r in st[KEY].values() for p in r["cards"] if p["q"] and (p["q"], p["n"]) == (gate.get("ref"), gate.get("n", 0))]
    for part in parts or [_of_letter(st, m, ts) for m in (o.get("basis"), *(o.get("answers") or ())) if _author(st, m)]:
        part.update(how="send" if part["q"] else "taken", out=oid)


def _of_letter(st, mid, ts):
    """The part a send without a card of the gate belongs to: the card with «Send» on this letter, else one of its own."""
    cards = (st[KEY].get(mid) or {}).get("cards") or []
    return next((p for p in reversed(cards) if p["how"] == "send"), None) or _add(st, [mid], {"q": None, "n": 0}, ts)


def _outs(st, ev, rec):
    """The fate of the letter's messages, by the core's facts. A refusal the bus told the author itself is not said again."""
    from core import busstate
    for part in rec["cards"]:
        o = st["bus"]["out"].get(part.get("out") or "") or {}
        how = ("sent" if part["q"] else "went") if o.get("status") in WENT else \
            "refused" if o.get("status") == "refused" else part["how"]
        if how != part["how"]:
            part.update(how=how, **({"code": str(o.get("code") or "-")} if how == "refused" else {}))
            rec["ts"] = ev["ts"]
            if how == "refused" and busstate.whose(o) == _name(st, rec):
                rec["told"] = _state(rec)


def _handled(st, rec):
    """The letter went by its cards and nothing of it waits: [(its request, the message)] to mark, so that the core does not
    say "not handled in 30 minutes" (busstate._clock). Not an outcome: that would change which session gets the answers
    to the liaison's later questions. One of several letters is not called handled by a guess."""
    hows, req = [p["how"] for p in rec["cards"]], st["bus"]["requests"].get(rec["of"][0])
    done = len(rec["of"]) == 1 and hows and hows[-1] in ("sent", "went", "dont") and not {"open", "send", "taken", "refused"} & set(hows)
    return [(req, p["out"]) for p in rec["cards"][::-1] if p["how"] in ("sent", "went")][:1] if req and done else []


@_guarded
def declined(st, ev, mid, why):
    """`hub bus decline` of a request (busstate._close). True — its author has had the owner's words on it at once, and
    the liaison's reason comes to it as the line of the letter, with no second turn on the same matter; else the
    refusal goes as an ordinary message, and there is nothing left to say in a line."""
    rec = (st.get(KEY) or {}).get(mid)
    if not rec or not rec["cards"]:
        return False
    late = rec["cards"][-1]["how"] == "words"
    _add(st, [mid], {"q": None, "n": 0, "how": "declined", "why": why or "-"}, ev["ts"])
    if not late:
        rec["told"] = _state(rec)
    return late


# --- the word to the author -----------------------------------------------------------------------------------------

def _name(st, rec):
    """The author by its present name: it may have been renamed since."""
    return identity.address(st, rec["s"]) or rec["s"]


def _reader(st, rec):
    """(who hears of the letter, how the letter is named to them): its author; of an executor that handed in or has left —
    whoever raised it, as its other messages (reducer._lands_at); (None, None) — nobody."""
    from core import reducer
    name, sessions = _name(st, rec), st["sessions"]
    for who in (reducer._lands_at(st, name), (sessions.get(name) or {}).get("raised_by")):
        if (sessions.get(who) or {}).get("state") not in OFF:
            return who, _letter(rec) if who == name else OF_EXECUTOR.format(letter=_letter(rec), name=name)
    return None, None


def _state(rec):
    return [[p["q"], p["n"], p["how"], p.get("out")] for p in rec["cards"]]


def tell(st, msg):
    """The next message is typed to a session (reducer._ride): _lines, as a step of its own."""
    _lines(st, {"seq": st.get("seq"), "ts": msg.get("since"), "type": "message typed"}, msg)


@_guarded
def _lines(st, ev, msg):
    """The letters whose state changed since the last word about them go at the end of the message, one line each. A message
    typed again keeps the lines it had; a command takes none (the end of its input is its arguments)."""
    if not on(st) or msg.get("command"):
        return
    name, had = msg["session"], msg.get("letter_lines") or {}
    lines = dict(had["lines"]) if had.get("to") == name else {}
    for key, rec in st[KEY].items():
        who, letter = _reader(st, rec) if _state(rec) != rec.get("told") else (None, None)
        if who == name:
            lines[key], rec["told"] = str(line(rec, letter)), _state(rec)
    if lines:
        msg["letter_lines"] = {"to": name, "lines": lines}


def tail(msg):
    """The lines of a message, for the session they were made for (as reducer._stale_text)."""
    got = msg.get("letter_lines")
    lines = got.get("lines") if isinstance(got, dict) and got.get("to") == msg["session"] else None
    return "\n\n" + HEAD + "".join(f"\n\u2014 {x}" for x in lines.values()) if lines and isinstance(lines, dict) else ""


# --- the words ------------------------------------------------------------------------------------------------------

def _letter(rec):
    if len(rec["of"]) > 1:
        return ONE_OF.format(ids=", ".join(rec["of"]))
    return LETTER.format(id=rec["of"][0], contact=rec["c"]) if rec["c"] else MESSAGE.format(id=rec["of"][0])


def line(rec, letter=None):
    """Where the letter stands, in one line."""
    out = [letter or _letter(rec), ": "]
    for n, part in enumerate(rec["cards"]):
        out += ["; "] * bool(n) + [HOW[part["how"]].format(**{k: part[k] for k in ("q", "out", "code", "why") if part.get(k)})]
    return coretext.join(*out, ".")


def rows(st, ref):
    """The lines of `hub show mN|qN` about the letter, in the reader's language; [] — the setting is off, or no letter."""
    with contextlib.suppress(Exception):   # the record itself is shown whatever becomes of this line
        recs = [r for r in ((st or {}).get(KEY) or {}).values() if ref in r["of"] or any(p["q"] == ref for p in r["cards"])]
        if not recs and on(st) and st.get("bus") and _author(st, ref):
            recs = [{"of": [ref], "c": st["messages"][ref].get("bus_to"), "cards": [_by_request(st["bus"], ref)]}]
        return [coretext.human(line(r)) for r in recs]
    return []


def _by_request(bus, mid):
    """The part of a letter the core does not follow (any more): by its request and the message that answered it."""
    req = bus["requests"].get(mid) or {}
    oid = req.get("went") or next((k for k, o in bus["out"].items() if o.get("basis") == mid or mid in (o.get("answers") or ())), None)
    if req.get("outcome") == "declined":
        return {"how": "declined", "why": req.get("why") or "-"}
    o = bus["out"].get(oid) or {}
    return {"how": "went" if o.get("status") in WENT else "refused" if o.get("status") == "refused" else "unknown", "out": oid,
            "code": o.get("code") or "-"}
