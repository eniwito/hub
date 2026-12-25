"""hub.json `"bus": {"letter_status": true}` (core/busletters.py): a session that wrote to another hub through the liaison
knows which card of the owner's decides its letter and what came of it.

Only the liaison heard the owner's answer on its form: the author wrote "the liaison's card, I do not know the number", called
an answered card open, and the owner's words meant for it («send an executor first») never reached it. The state of a letter
comes with the author's next message, one line, no turn of its own; the owner's words come at once, word for word; `hub
show` says it at any moment. Off by default: the state and the actions are then those of a core without it."""
import tests  # noqa: F401 — do not see the machine's settings
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from core import busstate, coretext, daemon, journal, liaison, reducer, views
from tests import test_bus_text_from_without_to as base
from tests.fakes import lang

CONTACT, OTHER = base.CONTACT, base.OTHER
HEAD = "Your letters to other hubs"
OWNER = {"channel": "web", "owner": True}


def question(text, to=CONTACT, about="The answer about the cart. Send?", labels=("Send", "Don't send")):
    return {"question": f"To: {to}. {about}", "header": "Bus", "multiSelect": False,
            "options": [{"label": x, "description": text if n == 0 else "Nothing goes out"} for n, x in enumerate(labels)]}


class Stand(base.Stand):
    MARK = {"bus_verbatim": 1, "bus_gate": {}, "bus_letters": 1}

    def ev(self, type_, entity=None, src="session", **data):
        self.seq += 1
        self.st, self.actions, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "src": src,
                                                              "type": type_, "entity": entity, "data": data})
        return why

    def ok(self, *args, **data):
        self.assertIsNone(self.ev(*args, **data))
        return self.seq

    def letter(self, text, sender="maps", to=CONTACT):
        """`hub send liaison --to <contact> "…"`: the letter's id."""
        return self.to_liaison(text, sender, bus_to=to, bus_to_via="local")

    def ask(self, *questions, on=(), rid=None):
        """The liaison's form in its turn on these messages: the card's id."""
        rid = rid or f"r{self.seq}"
        self.ok("turn.started", liaison.NAME, src="hook", marker=on[0], also=list(on[1:]))
        n = self.ok("permission.requested", liaison.NAME, src="hook", request_id=rid, tool="AskUserQuestion",
                    interactive=True, input={"questions": list(questions)})
        self.ok("turn.stopped", liaison.NAME, src="hook")
        return f"q{n}"

    def card(self, qid):
        return next(a for a in self.st["sessions"][liaison.NAME]["asks"] if a["id"] == qid)

    def answer(self, qid, *said):
        """The owner's answer on the card, one per question: a label is a press of that option, anything else his words."""
        ask = self.card(qid)
        qs = ask["input"]["questions"]
        picked = {q["question"]: [[o["label"] for o in q["options"]].index(v)] for q, v in zip(qs, said)
                  if v in [o["label"] for o in q["options"]]}
        self.ok("permission.answered", liaison.NAME, request_id=ask["request_id"], behavior="allow", plain=True, picked=picked,
                answers={q["question"]: v for q, v in zip(qs, said)}, **OWNER)
        return self.mid()

    def sends(self, text, to=CONTACT, on=None):
        """The liaison sends the text in its turn on a message; the core seals it: the message's id."""
        if on:
            self.ok("turn.started", liaison.NAME, src="hook", marker=on)
        o, why = self.send(to, text=text)
        self.assertIsNone(why)
        oid = f"o{self.seq}"
        self.ok("core.bus_out", src="core", out=oid, id=f"id-{oid}", envelope="x", exp=10 ** 9)
        return oid

    def went(self, text, sender="maps"):
        """A letter that went by its card: (its id, the card, the message)."""
        m = self.letter(text, sender)
        q = self.ask(question(text), on=[m])
        return m, q, self.sends(text, on=self.answer(q, "Send"))

    def hears(self, name="maps"):
        """What the session reads about its letters with its next message (the lines at the end of the typed text)."""
        for m in [m["id"] for m in self.st["messages"].values() if m["session"] == name and m["state"] == "typing"]:
            self.ok("turn.started", name, src="hook", marker=m)   # what the core typed before is read first
            self.ok("turn.stopped", name, src="hook")
        self.ok("message.received", src="web", to=name, text="go on", **OWNER)
        typed = [a for a in self.actions if a["do"] == "type" and a["session"] == name]
        self.assertEqual(len(typed), 1, self.actions)
        self.ok("turn.started", name, src="hook", marker=typed[0]["message"])
        self.ok("turn.stopped", name, src="hook")
        text = typed[0]["text"]
        return [x[2:] for x in text[text.index(HEAD):].split("\n")[1:] if x.startswith("— ")] if HEAD in text else []

    def told(self, name="maps"):
        """The ordinary messages of the core to the session."""
        return [m["text"] for m in self.st["messages"].values()
                if m["session"] == name and m["origin"] == " from core" and not m.get("fyi")]

    def shown(self, ref):
        """The lines of `hub show mN|qN` about the letter."""
        from core import busletters
        return busletters.rows(self.st, ref)

    def reminded(self):
        """The requests the core would call "not handled in 30 minutes" an hour later."""
        return [d["item"] for t, d in busstate.due(self.st, 1000 + self.seq + 3600) if t == "core.bus_stale"]


class Line(Stand, unittest.TestCase):
    def test_the_author_reads_the_cards_number_with_its_next_message_and_once(self):
        m = self.letter("The cart is ready.")
        q = self.ask(question("The cart is ready."), on=[m])
        self.assertEqual([a for a in self.actions if a.get("session") == "maps"], [])   # no turn for it
        self.assertEqual(self.told(), [])
        self.assertEqual(self.hears(), [f"Your letter {m} to {CONTACT}: the owner has it on card {q}, no answer yet."])
        self.assertEqual(self.hears(), [])

    def test_send_is_sent_only_by_the_cores_fact(self):
        m = self.letter("The cart is ready.")
        q = self.ask(question("The cart is ready."), on=[m])
        mo = self.answer(q, "Send")
        self.assertIn("has not gone out yet", self.hears()[0])
        oid = self.sends("The cart is ready.", on=mo)
        self.assertEqual(self.hears(), [f"Your letter {m} to {CONTACT}: sent as {oid} by card {q}."])

    def test_a_letter_that_went_before_the_author_heard_of_a_card_is_one_line(self):
        m, q, oid = self.went("The cart is ready.")
        self.assertEqual(self.hears(), [f"Your letter {m} to {CONTACT}: sent as {oid} by card {q}."])
        self.assertEqual((self.hears(), self.told()), ([], []))

    def test_a_refusal_of_the_gate_is_not_sent(self):
        m = self.letter("The cart is ready.")
        q = self.ask(question("The cart is ready."), on=[m])
        self.ok("turn.started", liaison.NAME, src="hook", marker=self.answer(q, "Send"))
        o, why = self.send(text="The cart is ready, the prices are final.")
        self.assertTrue(why)
        self.assertIsNone(o)
        self.assertIn("has not gone out yet", self.hears()[0])
        self.assertEqual(self.reminded(), [m])   # the liaison still has it to do

    def test_dont_send(self):
        m = self.letter("The cart is ready.")
        q = self.ask(question("The cart is ready."), on=[m])
        self.answer(q, "Don't send")
        self.assertEqual(self.told(), [])
        self.assertEqual(self.hears(), [f"Your letter {m} to {CONTACT}: the owner answered «Don't send» on card {q}."])

    def test_dont_send_in_the_owners_language(self):
        send, dont = lang.data("words", "bus_send")[0].capitalize(), lang.data("words", "bus_dont")[0].capitalize()
        m = self.letter("The cart is ready.")
        q = self.ask(question("The cart is ready.", labels=(send, dont)), on=[m])
        self.answer(q, dont)
        self.assertEqual(self.told(), [])
        self.assertIn(f"«Don't send» on card {q}", self.hears()[0])

    def test_a_closed_card_then_a_withdrawn_one(self):
        m = self.letter("The cart is ready.")
        q = self.ask(question("The cart is ready."), on=[m])
        self.ok("question.dismissed", liaison.NAME, src="web", request_id=self.card(q)["request_id"], **OWNER)
        self.assertEqual(self.hears(), [f"Your letter {m} to {CONTACT}: card {q} is closed without the owner's answer."])
        q2 = self.ask(question("The cart is ready."), on=[m])
        self.ok("question.withdrawn", liaison.NAME, id=q2, why="another text", **base.L)
        self.assertEqual(self.hears(), [f"Your letter {m} to {CONTACT}: card {q} is closed without the owner's answer; card {q2} is "
                                        "closed without the owner's answer."])

    def test_a_card_replaced_by_a_newer_one(self):
        m = self.letter("The cart is ready.")
        q = self.ask(question("The cart is ready."), on=[m])
        q2 = self.ask(question("The cart is ready!"), on=[m])
        self.ok("question.withdrawn", liaison.NAME, id=q, why="replaced", **base.L)
        self.assertEqual(self.hears(), [f"Your letter {m} to {CONTACT}: card {q} is closed without the owner's answer; the owner has "
                                        f"it on card {q2}, no answer yet."])
        self.assertEqual(self.shown(q), self.shown(q2))   # the old card names the one asked instead of it

    def test_a_letter_in_two_parts_is_one_line(self):
        m = self.letter("Part one. Part two.")
        q = self.ask(question("Part one."), question("Part two.", about="The second part. Send?"), on=[m])
        mo = self.answer(q, "Send", "Send")
        first = self.sends("Part one.", on=mo)
        self.assertEqual(self.hears(), [f"Your letter {m} to {CONTACT}: sent as {first} by card {q}; the owner answered «Send» on "
                                        f"card {q}, but it has not gone out yet."])
        second = self.sends("Part two.")
        self.assertEqual(self.hears(), [f"Your letter {m} to {CONTACT}: sent as {first} by card {q}; sent as {second} by card "
                                        f"{q}."])

    def test_a_command_takes_no_line(self):
        m = self.letter("The cart is ready.")
        self.ask(question("The cart is ready."), on=[m])
        self.ok("message.received", src="web", to="maps", text="/compact", **OWNER)
        self.assertEqual([HEAD in json.dumps(a) for a in self.actions if a["do"] == "type"], [False])


class Words(Stand, unittest.TestCase):
    def one(self, said, labels=("Send", "Don't send")):
        m = self.letter("The cart is ready.")
        q = self.ask(question("The cart is ready.", labels=labels), on=[m])
        self.answer(q, said)
        return m, q

    def test_the_owners_words_come_at_once_word_for_word(self):
        for said in ("send an executor to redo it first", "Is it «maps» or \"geo\"?\nCheck\n\n- the code\n- the prices",
                     "Send, but later", "long " * 900 + "end"):
            with self.subTest(said=said[:30]):
                self.setUp()
                m, q = self.one(said)
                (text,) = self.told()
                self.assertTrue(text.startswith(f"Your letter {m} to {CONTACT}: the owner answered card {q} not with «Send»:\n"
                                                f"«{said}»\n"), text)
                self.assertEqual([a["session"] for a in self.actions if a["do"] == "type"].count("maps"), 1)

    def test_they_are_the_cores_message_and_close_no_card_of_the_author(self):
        self.ok("turn.started", "maps", src="hook", marker=None)
        n = self.ok("permission.requested", "maps", src="hook", request_id="own", tool="AskUserQuestion", interactive=True,
                    input=question("x") and {"questions": [{"question": "Merge?", "options": [{"label": "Yes"}]}]})
        self.ok("turn.stopped", "maps", src="hook")
        self.one("yes, do it")
        self.assertEqual([a["id"] for a in self.st["sessions"]["maps"]["asks"]], [f"q{n}"])
        (msg,) = [m for m in self.st["messages"].values() if m["session"] == "maps" and m["origin"] == " from core"]
        self.assertFalse(any(msg.get(k) for k in ("from_owner", "answers_question", "re", "on_behalf")))
        self.assertIn("This is not the owner's yes to anything else", msg["text"])

    def test_words_typed_to_the_liaison_answer_the_card_too(self):
        m = self.letter("The cart is ready.")
        q = self.ask(question("The cart is ready."), on=[m])
        self.owner_says("who said it is the cart?")
        (text,) = self.told()
        self.assertIn(f"card {q} not with «Send»:\n«who said it is the cart?»\n", text)

    def test_another_option_is_told_by_its_label(self):
        m, q = self.one("Wait for the prices", labels=("Send", "Don't send", "Wait for the prices"))
        (text,) = self.told()
        self.assertIn(f"card {q} not with «Send»:\nthe option «Wait for the prices»\n", text)

    def test_files_attached_under_a_press_are_no_words(self):
        self.one("Don't send\n\nAttached files:\n- /tmp/a.png")
        self.assertEqual(self.told(), [])

    def test_more_context_is_no_answer_to_the_author(self):
        from core import owner
        self.one(owner.MORE_CONTEXT)
        self.assertEqual(self.told(), [])
        self.assertIn("asked for more context", self.hears()[0])

    def test_the_text_the_owner_changed_goes_and_is_one_line(self):
        m, q = self.one("say it is late")
        q2 = self.ask(question("The cart is late."), on=[self.mid()])
        self.assertEqual(self.shown(q), self.shown(q2))   # the old card names the one asked instead of it
        self.assertEqual(len(self.shown(q)), 1)
        oid = self.sends("The cart is late.", on=self.answer(q2, "Send"))
        self.assertEqual(self.hears(), [f"Your letter {m} to {CONTACT}: the owner answered card {q}, not with «Send»; sent as "
                                        f"{oid} by card {q2}."])
        self.assertEqual(len(self.told()), 1)

    def test_the_liaisons_decline_after_his_words_is_a_line_not_a_second_message(self):
        m, q = self.one("check the code first")
        self.ok("bus.decline_requested", inbox=m, why="the owner: check the code first", **base.L)
        self.assertEqual(len(self.told()), 1)
        (line,) = self.hears()
        self.assertEqual(line, f"Your letter {m} to {CONTACT}: the owner answered card {q}, not with «Send»; the liaison declined "
                               "it: the owner: check the code first.")
        self.assertEqual(self.shown(m), [line])

    def test_a_decline_with_nothing_said_before_comes_as_ever(self):
        m = self.letter("The cart is ready.")
        self.ok("bus.decline_requested", inbox=m, why="it is internal", **base.L)
        self.assertEqual(self.told(), [f"The liaison declined your request {m} (contact {CONTACT}): nothing was sent. Its "
                                       "reason: it is internal."])
        self.assertEqual(self.hears(), [])
        self.assertEqual(self.shown(m), [f"Your letter {m} to {CONTACT}: the liaison declined it: it is internal."])

    def test_the_reader_gets_it_in_the_owners_language_too(self):
        self.one("check it")
        (msg,) = [m for m in self.st["messages"].values() if m["session"] == "maps" and m["origin"] == " from core"]
        ru = coretext.shown(msg, "ru")
        self.assertIn("«check it»", ru)
        self.assertNotIn("Your letter", ru)


class Whose(Stand, unittest.TestCase):
    def test_two_letters_of_one_author_told_apart_by_the_text_of_send(self):
        a, b = self.letter("Text: The cart is ready. Words: go"), self.letter("Text: The map is late. Words: go")
        q = self.ask(question("The map is late."), on=[a, b])
        self.assertEqual(self.hears(), [f"Your letter {b} to {CONTACT}: the owner has it on card {q}, no answer yet."])

    def test_two_letters_of_one_author_the_core_cannot_tell(self):
        a, b = self.letter("The cart is ready."), self.letter("The map is late.")
        q = self.ask(question("Both are fine."), on=[a, b])
        self.assertEqual(self.hears(), [f"One of your letters {a}, {b} (the core cannot tell which): the owner has it on card {q}, "
                                        "no answer yet."])
        self.assertEqual(self.shown(a), self.shown(b))
        self.answer(q, "check it first")
        self.assertTrue(self.told()[0].startswith(f"One of your letters {a}, {b} "))

    def test_two_authors_in_one_turn_each_hears_of_its_own(self):
        a, b = self.letter("The cart is ready."), self.letter("The map is late.", sender="api")
        q = self.ask(question("The cart is ready."), question("The map is late.", about="The map. Send?"), on=[a, b])
        self.answer(q, "Send", "ask me tomorrow")
        self.assertEqual(self.told("maps"), [])
        (text,) = self.told("api")
        self.assertIn("«ask me tomorrow»", text)
        self.assertNotIn(a, text)
        self.assertEqual([x.split(":")[0] for x in self.hears("maps")], [f"Your letter {a} to {CONTACT}"])

    def test_two_authors_the_core_cannot_tell_hear_nothing(self):
        a, b = self.letter("The cart is ready."), self.letter("The map is late.", sender="api")
        q = self.ask(question("All is well."), on=[a, b])
        self.answer(q, "check it first")
        for name in ("maps", "api"):
            self.assertEqual((self.told(name), self.hears(name)), ([], []))
        self.assertEqual(self.shown(q), [])

    def test_two_authors_told_apart_by_the_name_in_the_question(self):
        a, b = self.letter("The cart is ready."), self.letter("The map is late.", sender="api")
        self.ask(question("All is well.", about="The session api asks. Send?"), on=[a, b])
        self.assertEqual((len(self.hears("maps")), len(self.hears("api"))), (0, 1))

    def test_a_form_for_another_hub_is_not_about_the_letter(self):
        m = self.letter("The cart is ready.")
        for to in (OTHER, "nobody-hub"):   # a hub the core does not know is another one too
            self.ask(question("The cart is ready.", to=to), on=[m])
            self.assertEqual(self.hears(), [])

    def test_a_contact_named_in_another_way(self):
        # «To:» is read by the gate (busgate._to): a name the owner gave the contact is the same hub
        self.st["bus"]["contacts"][CONTACT]["alias"] = "Map people"
        m = self.letter("The cart is ready.")
        self.ask(question("The cart is ready.", to="Map people"), on=[m])
        self.assertEqual(len(self.hears()), 1)

    def test_a_message_without_to(self):
        m = self.to_liaison("The owner asks to answer: Text: «Are the tiles ready?»")
        q = self.ask(question("Are the tiles ready?"), on=[m])
        self.assertEqual(self.hears(), [f"Your message {m} to the liaison: the owner has it on card {q}, no answer yet."])

    def test_the_owners_own_words_are_nobodys_letter(self):
        m = self.owner_says("Tell maps-hub the tiles are late")
        self.ask(question("The tiles are late."), on=[m])
        self.assertEqual(self.st["bus_letters"], {})

    def test_an_executor_that_handed_in_is_not_woken_its_raiser_hears(self):
        self.st["sessions"]["api"].update(role="executor", raised_by="maps")
        with mock.patch.object(reducer.executors, "dormant", lambda s: bool(s) and s["name"] == "api"):
            m = self.letter("The cart is ready.", sender="api")
            q = self.ask(question("The cart is ready."), on=[m])
            self.assertEqual(self.hears(), [f"Your letter {m} to {CONTACT} (written by your executor api): the owner has it on "
                                            f"card {q}, no answer yet."])
            self.answer(q, "check it first")
            (text,) = self.told("maps")
            self.assertIn("written by your executor api", text)
            self.assertEqual(self.told("api"), [])

    def test_a_removed_author_with_nobody_above(self):
        m = self.letter("The cart is ready.")
        q = self.ask(question("The cart is ready."), on=[m])
        self.st["sessions"]["maps"]["state"] = "removed"
        self.answer(q, "check it first")
        self.assertEqual(self.told(), [])

    def test_a_renamed_author(self):
        m = self.letter("The cart is ready.")
        self.ask(question("The cart is ready."), on=[m])
        self.ok("session.renamed", "maps", to="atlas", **OWNER)
        self.st["sessions"]["atlas"]["state"] = "idle"   # raised again under the new name
        self.assertEqual(len(self.hears("atlas")), 1)


class Handled(Stand, unittest.TestCase):
    def loose(self):
        """The liaison asks about a letter in a turn that also has another hub's words (the core sees no asker then), and
        sends its own text: the case of the false "not handled"."""
        m = self.letter("The cart is ready.")
        q = self.ask(question("Our cart is ready."), on=[m])
        mo = self.answer(q, "Send")
        self.st["messages"]["m0x"] = {**self.st["messages"][m], "id": "m0x", "channel": "hubbus", "sender": None, "bus_to": None}
        self.ok("turn.started", liaison.NAME, src="hook", marker=mo, also=["m0x"])
        o, why = self.send(text="Our cart is ready.")
        self.assertIsNone(why)
        self.assertEqual((o.get("answers"), o.get("asker")), (None, None))
        return m, q, f"o{self.seq}"

    def test_a_letter_that_went_in_the_liaisons_words_is_handled(self):
        m, q, oid = self.loose()
        self.assertEqual(self.reminded(), [m])   # requested is not sent yet
        self.ok("core.bus_out", src="core", out=oid, id="id-1", envelope="x", exp=10 ** 9)
        self.assertEqual(self.reminded(), [])
        self.assertEqual(self.hears(), [f"Your letter {m} to {CONTACT}: sent as {oid} by card {q}."])

    def test_a_refusal_leaves_it_open(self):
        m, q, oid = self.loose()
        self.ok("core.bus_send_refused", src="core", out=oid, code="too_big")
        self.assertEqual(self.reminded(), [m])
        self.assertIn(f"{oid} was refused (too_big)", self.hears()[0])

    def test_the_other_hubs_refusal_reaches_the_author(self):
        m, q, oid = self.loose()
        self.ok("core.bus_out", src="core", out=oid, id="id-1", envelope="x", exp=10 ** 9)
        self.ok("core.bus_delivered", src="core", of="id-1", hub=base.FP, status="refused", code="blocked")
        self.assertEqual(self.hears(), [f"Your letter {m} to {CONTACT}: {oid} was refused (remote:blocked)."])

    def test_a_refusal_the_bus_tells_itself_is_told_once(self):
        m, q, oid = self.went("The cart is ready.")
        self.ok("core.bus_delivered", src="core", of=f"id-{oid}", hub=base.FP, status="refused", code="blocked")
        self.assertEqual(len(self.told()), 1)
        self.assertEqual(self.hears(), [])


class Restart(Stand, unittest.TestCase):
    def again(self, **mark):
        """The core stops with a snapshot and starts with these marks."""
        self.st = reducer.restore({"seq": self.seq, "data": json.loads(json.dumps({"state": self.st}))})
        self.ok("core.started", src="core", **{**self.MARK, **mark})

    def test_an_answer_after_a_restart(self):
        m = self.letter("The cart is ready.")
        q = self.ask(question("The cart is ready."), on=[m])
        self.assertEqual(len(self.hears()), 1)
        self.again()
        self.assertEqual(self.hears(), [])
        self.answer(q, "check it first")
        self.assertEqual(len(self.told()), 1)

    def test_a_card_asked_before_it_was_on_is_not_followed_the_next_one_is(self):
        self.again(bus_letters=0)
        m = self.letter("The cart is ready.")
        q = self.ask(question("The cart is ready."), on=[m])
        self.again()
        self.assertEqual(self.hears(), [])
        q2 = self.ask(question("The cart is ready!"), on=[self.answer(q, "Send")])   # the liaison asks again, in the turn on
        self.assertEqual(self.told(), [])                                            # the answer to the old form
        self.assertEqual(self.hears(), [f"Your letter {m} to {CONTACT}: the owner has it on card {q2}, no answer yet."])

    def test_turned_off_it_leaves_no_trace(self):
        m = self.letter("The cart is ready.")
        self.ask(question("The cart is ready."), on=[m])
        self.again(bus_letters=0)
        self.assertNotIn("bus_letters", self.st)
        self.assertEqual(self.hears(), [])


class Broken(unittest.TestCase):
    """An error of this note is not the event's: with it reducer.reduce would refuse the owner's answer, a send, a message to
    a session. The event is folded as with the setting off, the status is off until the next start, the hub hears once."""

    NOTICE = "The status of letters to other hubs"

    class Hub(Stand):
        def __init__(self, mark):
            self.MARK = {**Stand.MARK, "bus_letters": mark}
            self.setUp()

        def __getattr__(self, name):   # the assertions of the stand's steps
            return getattr(unittest.TestCase(), name)

    def setUp(self):
        self.on, self.off = self.Hub(1), self.Hub(0)
        self.m = self.both(lambda h: h.letter("The cart is ready."))
        self.q = self.both(lambda h: h.ask(question("The cart is ready."), on=[self.m]))

    def both(self, step):
        got = [step(h) for h in (self.on, self.off)]
        self.assertEqual(got[0], got[1])
        return got[0]

    def notices(self):
        return [m for m in self.on.st["messages"].values() if self.NOTICE in m["text"]]

    def same(self):
        """The hub went on as one with the setting off, but for one notice to the hub session."""
        (notice,) = self.notices()
        self.assertEqual(notice["session"], "hub")
        self.assertRegex(notice["text"], r"\w+\.py:\d+")
        on, off = (json.loads(json.dumps(h.st)) for h in (self.on, self.off))
        del on["messages"][notice["id"]]
        self.assertNotIn("bus_letters", on)
        self.assertEqual(on, off)
        self.assertNotIn(HEAD, json.dumps(self.on.actions))

    def test_a_broken_record_does_not_refuse_the_event(self):
        steps = {
            "send": lambda h: h.answer(self.q, "Send"),
            "words": lambda h: h.answer(self.q, "check it first"),
            "sending": lambda h: h.sends("The cart is ready.", on=h.answer(self.q, "Send")),
            "decline": lambda h: h.ok("bus.decline_requested", inbox=self.m, why="it is internal", **base.L),
            "typing": lambda h: h.ok("message.received", src="web", to="maps", text="go on", **OWNER),
            "start": lambda h: h.ok("core.started", src="core", **h.MARK),
        }
        for bad in ("abc", {"cards": None}, {"cards": [{}]}):
            for name, step in steps.items():
                with self.subTest(step=name, bad=bad):
                    self.setUp()
                    self.on.st["bus_letters"][self.m] = bad
                    self.both(step)
                    self.same()

    def test_the_whole_state_of_another_shape(self):
        self.on.st["bus_letters"] = ["abc"]
        self.both(lambda h: h.answer(self.q, "Send"))
        self.same()

    def test_an_error_while_the_line_is_made(self):
        from core import busletters
        with mock.patch.object(busletters, "line", side_effect=KeyError("x")):
            self.both(lambda h: h.ok("message.received", src="web", to="maps", text="go on", **OWNER))
        self.same()

    def test_an_error_at_the_send_itself(self):
        from core import busletters
        with mock.patch.object(busletters, "_sending", side_effect=ValueError("x")):
            self.both(lambda h: h.sends("The cart is ready.", on=h.answer(self.q, "Send")))
        self.same()

    def test_nothing_is_left_half_done(self):
        # one form about two letters: the word on the first is ready when the second one breaks
        m2 = self.both(lambda h: h.letter("The map is late.", sender="api"))
        q = self.both(lambda h: h.ask(question("The cart is ready."), question("The map is late.", about="The map. Send?"),
                                      on=[self.m, m2]))
        self.on.st["bus_letters"][m2]["cards"][0]["ask"] = "abc"
        self.both(lambda h: h.answer(q, "check it first", "check it first"))
        self.assertEqual(self.on.told("maps"), [])
        self.same()

    def test_a_message_that_could_not_be_made_leaves_nothing(self):
        m2 = self.both(lambda h: h.letter("The map is late.", sender="api"))
        q = self.both(lambda h: h.ask(question("The cart is ready."), question("The map is late.", about="The map. Send?"),
                                      on=[self.m, m2]))
        made = reducer.new_message

        def breaks(st, mid, name, *args, **kw):
            msg = made(st, mid, name, *args, **kw)
            if name == "api":
                st["sessions"][name]["state"] = "abc"
                raise ValueError("x")
            return msg
        for h in (self.on, self.off):
            h.st["sessions"]["maps"]["state"] = "asleep"   # the word would wake it
        with mock.patch.object(reducer, "new_message", breaks):
            self.both(lambda h: h.answer(q, "check it first", "check it first"))
        self.same()

    def test_it_is_on_again_after_the_next_start(self):
        self.on.st["bus_letters"][self.m] = "abc"
        self.on.hears()
        self.on.hears()
        self.assertEqual(len(self.notices()), 1)
        self.on.ok("core.started", src="core", **self.on.MARK)
        self.on.ask(question("The cart is ready!"), on=[self.m])
        self.assertEqual(len(self.on.hears()), 1)
        self.assertEqual(len(self.notices()), 1)

    def test_the_commands_go_on_without_the_line(self):
        from core import busletters
        self.on.st["bus_letters"][self.m] = "abc"
        self.assertEqual((busletters.rows(self.on.st, self.m), busletters.rows(self.on.st, self.q)), ([], []))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(busletters.say_where("abc", "m7"), 0)
        self.assertEqual(busletters.tail({"session": "maps", "letter_lines": "abc"}), "")
        self.assertEqual(busletters.tail({"session": "maps", "letter_lines": {"to": "maps", "lines": "abc"}}), "")


class Off(Stand, unittest.TestCase):
    MARK = {"bus_verbatim": 1, "bus_gate": {}}

    def test_nothing_is_said_and_nothing_is_kept(self):
        m, q, oid = self.went("The cart is ready.")
        m2 = self.letter("The map is late.")
        self.answer(self.ask(question("The map is late."), on=[m2]), "check it first")
        self.assertEqual((self.hears(), self.told()), ([], []))
        self.ok("bus.decline_requested", inbox=m2, why="later", **base.L)
        self.assertEqual(len(self.told()), 1)
        self.assertNotIn("letters", busstate.view(self.st))
        self.assertNotIn("letter_lines", json.dumps(self.st))
        self.assertNotIn("bus_letters", self.st)
        self.assertEqual((self.shown(m), self.shown(q)), ([], []))


class Setting(unittest.TestCase):
    def started(self, config):
        hub = daemon.Hub.__new__(daemon.Hub)
        hub.config, hub.host = config, None
        with mock.patch.object(daemon.Hub, "app_release", lambda s: None):
            return hub.started_data().get("bus_letters")

    def test_only_true_turns_it_on(self):
        self.assertEqual(self.started({"bus": {"letter_status": True}}), 1)
        for bad in ({}, {"bus": None}, {"bus": []}, *({"bus": {"letter_status": v}} for v in (False, None, 0, -1, 1, "abc", "true", {}))):
            with self.subTest(config=bad):
                self.assertIsNone(self.started(bad))


class Shown(Stand, unittest.TestCase):
    """`hub show mN|qN` and the line of `hub send liaison --to`."""

    def test_at_every_step(self):
        m = self.letter("The cart is ready.")
        head = f"Your letter {m} to {CONTACT}: "
        self.assertEqual(self.shown(m), [head + "the core knows no card on it and no message sent for it yet."])
        q = self.ask(question("The cart is ready."), on=[m])
        self.assertEqual(self.shown(m), [head + f"the owner has it on card {q}, no answer yet."])
        self.assertEqual(self.shown(q), self.shown(m))
        oid = self.sends("The cart is ready.", on=self.answer(q, "Send"))
        self.assertEqual(self.shown(m), [head + f"sent as {oid} by card {q}."])
        self.st["bus_letters"].clear()   # no longer followed: the request says it
        self.assertEqual(self.shown(m), [head + f"sent as {oid}."])
        self.st.pop("bus")   # a hub that never had the bus on
        self.assertEqual((self.shown(m), self.shown(q)), ([], []))

    def test_the_command_prints_it(self):
        state = tempfile.mkdtemp(prefix="letters-")
        j = journal.Journal(os.path.join(state, "journal.jsonl"))
        m = self.letter("The cart is ready.")
        q = self.ask(question("The cart is ready."), on=[m])
        for _ in range(self.seq - 1):
            j.append("session.gist", "maps", {"text": "x"})
        j.append("message.received", None, {"to": liaison.NAME, "text": "The cart is ready.", "sender": "maps", "channel": "session"})
        reader = mock.Mock(spec=["state"], state=self.st)
        with mock.patch.object(views.journal, "event_at", lambda *a, **k: {
                "seq": int(m[1:]), "ts": 1, "type": "message.received", "data": {"to": liaison.NAME, "text": "The cart", "sender": "maps"}}):
            out = views.entry(state, m, reader, tz="UTC")
        self.assertEqual(out[1:], [f"Your letter {m} to {CONTACT}: the owner has it on card {q}, no answer yet.", "", "The cart"])

    def test_the_send_command_says_where_to_look(self):
        from core import busletters
        for seen, want in (({"letters": True}, "hub show m7"), ({}, "")):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(busletters.say_where(seen, "m7"), 0)
            self.assertIn(want, out.getvalue())
            self.assertEqual(bool(out.getvalue()), bool(want))
        self.assertTrue(busstate.view(self.st).get("letters"))


if __name__ == "__main__":
    unittest.main()
