"""The gate of the bus (core/busgate.py): the owner's word goes only to the hub he was asked about or named, whole, and as he
saw it. One rule for a form, a dictation, `--text-from`, a file and what he types after closing the card: the hub is the one a
«To: <contact>.» names (the form's, or his own), or the one he wrote to; never that of the request behind the question."""
import tests  # noqa: F401
import re
import unittest

from core import busgate, i18n, liaison
from tests import test_bus_gate as gate

CONTACT, OTHER = gate.CONTACT, gate.base.OTHER
TEXT = "The tiles are late"
ASKED = ("Wait", "Later")   # a form with no «Send»: he answers it in his own words


class Asked(gate.FileStand, unittest.TestCase):
    """A session's request is to maps-hub; the liaison asks about it, and he types the answer."""

    def ask(self, question, labels=ASKED, text="nothing", request=None):
        return self.form("r1", request or self.asked("The tiles?"), gate.form(text, question=question, labels=labels))

    def nowhere(self, word, *hubs, **more):
        for to in hubs or (CONTACT, OTHER):
            self.refused(self.send(contact=to, text=TEXT, owner_words=word, **more), "cannot tell which hub")

    def test_his_answer_goes_to_the_hub_the_question_names_not_to_that_of_the_request(self):
        for labels in (ASKED, ("Send", "Don't send")):
            for typed in (TEXT, f"«{TEXT}».\n"):
                with self.subTest(labels=labels, typed=typed):
                    self.setUp()
                    self.ask(f"To: {OTHER}. What do I say?", labels)
                    word = self.owner_says(typed)
                    self.refused(self.send(text=TEXT, owner_words=word), f"go to {OTHER}, not to {CONTACT}")
                    o, why = self.send(contact=OTHER, text=TEXT, owner_words=word)
                    self.assertEqual((why, o["gate"]), (None, {"by": "owner", "ref": word}))

    def test_a_question_that_names_no_hub_lets_his_answer_go_nowhere(self):
        for question in ("What do I tell Marina?", "What do I answer them?", f"{CONTACT} or {OTHER}: what do I write?",
                         "To: nobody. What do I say?"):
            with self.subTest(question=question):
                self.setUp()
                self.ask(question)
                self.nowhere(self.owner_says(TEXT))

    def test_nor_one_that_names_a_hub_not_checked_yet(self):
        self.st["bus"]["contacts"][OTHER]["verified"] = False
        self.ask(f"To: {OTHER}. Send?", ("Send", "Don't send"))
        self.nowhere(self.owner_says(TEXT), CONTACT)   # to the other one the bus itself refuses

    def test_a_form_of_two_questions_about_two_hubs(self):
        both = [gate.form("nothing", question=f"To: {to}. What do I say?", labels=ASKED)["questions"][0] for to in (CONTACT, OTHER)]
        self.form("r1", self.asked("The tiles?"), {"questions": both})
        self.nowhere(self.owner_says(TEXT))

    def test_by_reference_and_with_a_file(self):
        m = self.request("The tiles?", "report.pdf")
        self.ask(f"To: {OTHER}. What do I say?", request=m)
        typed = "Take \"report.pdf\""
        word = self.owner_says(typed)
        self.refused(self.send(text=typed, owner_words=word, files_from=m), OTHER)
        self.ev("turn.started", liaison.NAME, src="hook", marker=word)
        self.refused(self.send(text_from=word), OTHER)

    def test_what_he_types_after_closing_the_card_answers_no_question(self):
        qid = self.ask(f"To: {OTHER}. What do I say?")
        self.assertIsNone(self.ev("question.dismissed", liaison.NAME, src="web", request_id="r1", card=qid, channel="web", owner=True))
        self.nowhere(self.owner_says(TEXT))

    def test_the_hub_he_wrote_it_to_himself(self):
        def typed():
            self.assertIsNone(self.ev("message.received", None, src="cli", to=liaison.NAME, text=TEXT, channel="cli", owner=True,
                                      bus_to=OTHER, bus_to_via="local"))
            return self.mid()
        word = typed()
        self.refused(self.send(text=TEXT, owner_words=word), OTHER)
        self.assertIsNone(self.send(contact=OTHER, text=TEXT, owner_words=word)[1])
        self.ask("How long do I keep the draft?")   # it closes a question about no hub: his --to says which
        word = typed()
        self.assertTrue(self.st["messages"][word].get("answers_question"))
        self.assertIsNone(self.send(contact=OTHER, text=TEXT, owner_words=word)[1])
        self.ask(f"To: {CONTACT}. What do I say?")   # it closes a question about another hub: which of the two is not known
        word = typed()
        self.assertTrue(self.st["messages"][word].get("answers_question"))
        self.nowhere(word)


class InTheField(gate.FileStand, unittest.TestCase):
    """He types the answer in the card's own field, or replies to the card in Telegram: permission.answered, and the message
    about it is the core's note."""

    def ask(self, question=f"To: {OTHER}. What do I say?", labels=ASKED):
        self.form("r1", self.asked("The tiles?"), gate.form("nothing", question=question, labels=labels))
        return question

    def types(self, question, words, **more):
        self.assertIsNone(self.ev("permission.answered", liaison.NAME, request_id="r1", behavior="allow", **{
            "channel": "web", "owner": True, "answers": {question: words}, **more}))
        return self.mid()

    def test_it_goes_to_the_hub_of_the_question_once(self):
        for channel in ("web", "telegram"):
            for typed in (TEXT, f"«{TEXT}»", f"To: {OTHER}. {TEXT}"):
                with self.subTest(channel=channel, typed=typed):
                    self.setUp()
                    word = self.types(self.ask(), typed, channel=channel)
                    self.refused(self.send(text=TEXT, owner_words=word), f"go to {OTHER}, not to {CONTACT}")
                    o, why = self.send(contact=OTHER, text=TEXT, owner_words=word)
                    self.assertEqual((why, o["gate"]), (None, {"by": "owner", "ref": word}))
                    self.refused(self.send(contact=OTHER, text=TEXT, owner_words=word), "sends it once")

    def test_only_what_he_typed_himself_and_whole(self):
        for words, more in (("Do not say yet: " + TEXT, {}), ("Later", {"picked": None}), (TEXT, {"channel": "cli"}),
                            (TEXT, {"channel": "mod:notes"})):
            with self.subTest(words=words, more=more):
                self.setUp()
                question = self.ask()
                word = self.types(question, words, **{k: v for k, v in more.items() if v})
                self.refused(self.send(contact=OTHER, text=words if words == "Later" else TEXT, owner_words=word))

    def test_a_press_with_a_comment_is_not_what_he_typed(self):
        price = "We accept the new price"   # its long description the page cut: the answer comes with no `picked`
        said = f"{price} \u2014 from May"
        word = self.types(self.ask(labels=(price, "Later")), said)
        self.refused(self.send(contact=OTHER, text=said, owner_words=word))

    def test_a_question_that_names_no_hub(self):
        word = self.types(self.ask("What do I say?"), TEXT)
        for to in (CONTACT, OTHER):
            self.refused(self.send(contact=to, text=TEXT, owner_words=word), "cannot tell which hub")


class OneWordOneMessage(gate.Stand, unittest.TestCase):
    """One message of his sends its text once, like a press; what was refused may go again."""

    def words(self):
        word = self.owner_says(f"To: {CONTACT}. {TEXT}")
        return lambda: self.send(text=TEXT, owner_words=word)

    def by_press(self):
        self.card(TEXT, marker=self.asked("x"))
        self.press("r1", "Send")
        return lambda: self.send(text=TEXT)

    def test_it_goes_once(self):
        for ground, says in ((self.words, "sends it once"), (self.by_press, "one «Send» sends one message")):
            with self.subTest(says=says):
                self.setUp()
                send = ground()
                self.assertIsNone(send()[1])
                self.refused(send(), says)

    def test_what_was_refused_goes_again(self):
        for ground in (self.words, self.by_press):
            with self.subTest(ground=ground.__name__):
                self.setUp()
                send = ground()
                self.assertIsNone(send()[1])
                key = next(k for k, o in self.st["bus"]["out"].items() if o.get("gate"))
                self.assertIsNone(self.ev("core.bus_send_refused", None, src="core", out=key, code="rate"))
                self.assertEqual(self.st["bus"]["out"][key]["status"], "refused")
                self.assertIsNone(send()[1])
                self.refused(send())


class Whole(gate.Stand, unittest.TestCase):
    """His own message is a ground when the text is all he typed: a part of it may say the opposite."""

    def test_a_part_of_his_message_does_not_go(self):
        for typed, part in ((f"To: {CONTACT}. Do not say yet that the prices go up", "the prices go up"),
                            (f"To: {CONTACT}. We do not agree to the new price", "agree to the new price"),
                            (f"To: {CONTACT}. Not yet: {TEXT}", TEXT), (f"To: {CONTACT}.\n{TEXT}\nBut ask me first", TEXT),
                            (f"To: {CONTACT}. {TEXT}?", TEXT)):
            with self.subTest(typed=typed):
                word = self.owner_says(typed)
                self.refused(self.send(text=part, owner_words=word), "cannot tell which hub")
                self.assertIsNone(self.send(text=typed.split(".", 1)[1].strip(), owner_words=word)[1])   # all of it goes

    def test_every_way_to_write_whom_it_is_for(self):
        for typed in (f"To: {CONTACT}\n{TEXT}", f"to: «{CONTACT}», {TEXT}.", f"To: {CONTACT} — {TEXT}", f"To: {CONTACT} - {TEXT}", f"To: {CONTACT} | {TEXT}", f"To: {CONTACT}: «{TEXT}»"):
            with self.subTest(typed=typed):
                name = typed.replace("«maps-hub»", "maps-hub")
                self.assertIsNone(self.send(text=TEXT, owner_words=self.owner_says(name))[1])


class ByVoice(gate.Stand, unittest.TestCase):
    """Words sent by voice (core/spoken.py) let nothing out: anyone near the microphone could have said them. Dictated ones
    he sent by a press are his."""

    def said(self, spoken):
        self.assertIsNone(self.ev("message.received", None, src="web", to="maps", channel="web", owner=True, spoken=spoken,
                                  text=f"To: {CONTACT}. {TEXT}"))
        m = self.mid()
        self.assertEqual(self.st["messages"][m]["spoken"], spoken)
        return m

    def test_only_the_words_he_sent_himself_go(self):
        self.ev("core.started", None, src="core", pid=1, spoken=1, bus_verbatim=1, bus_gate={})
        self.refused(self.send(text=TEXT, owner_words=self.said("sent")), "the core found none")
        self.assertIsNone(self.send(text=TEXT, owner_words=self.said("draft"))[1])


class EveryLanguage(unittest.TestCase):
    """The words the core reads in a form stand in its advice as it reads them, in every language of the hub: a translated
    «To:» or «Send» would send the liaison round in a circle."""

    def test_the_advice_names_the_words_the_core_reads(self):
        to, send = busgate._said_in("bus_to", "to"), busgate._said_in("bus_send", "send")
        for lang in i18n.ready():
            t = lambda key, **p: i18n.tr(lang, "core.busgate." + key, **p)   # noqa: E731, B023
            with self.subTest(lang=lang):
                for text in (t("other_hub", ref="q1", to="x", name="maps-hub"), t("no_hub", ref="q1", name="maps-hub"),
                             t("ask_back", hub="maps-hub", thread="t1")):
                    self.assertIn(re.search(r"(\w+)\s*: maps-hub\.", text)[1].casefold(), to)
                for text in (t("needed"), t("ask_back", hub="maps-hub", thread="t1"), t("deputy_how")):
                    self.assertTrue(any(w in busgate.flat(text).casefold() for w in send), text)
                self.assertIn(i18n.tr(lang, "core.bussecret.card_no"), t("given_unseen"))   # the button is on his card by this name
                self.assertRegex(t("needed").casefold(), "|".join(f"{w}: <" for w in to))
                self.assertTrue(t("needed").startswith("gate: "))   # the instruction names a refusal of the gate by it


class SameHub(gate.Stand, unittest.TestCase):
    """The word is for the hub that had the name then: a contact removed and another added under its name is another hub."""

    def swap(self):
        self.assertIsNone(self.ev("core.bus_contact_removed", None, src="core", name=CONTACT))
        self.assertIsNone(self.ev("core.bus_contact_added", None, src="core", name=CONTACT, fp="hb1-another", label="Maps",
                                  status="known", verified=True))

    def test_a_press_and_a_dictation_before_it(self):
        self.card(TEXT, marker=self.asked(TEXT))
        self.press("r1", "Send")
        word = self.owner_says(f"To: {CONTACT}. Yes")
        self.swap()
        self.refused(self.send(text=TEXT), "changed since his word")
        self.refused(self.send(text="Yes", owner_words=word), "changed since his word")

    def test_his_words_after_it_on_a_question_asked_before(self):
        self.form("r1", self.asked("x"), gate.form("nothing", question=f"To: {CONTACT}. What do I say?", labels=ASKED))
        self.swap()
        self.refused(self.send(text=TEXT, owner_words=self.owner_says(TEXT)), "changed since his word")

    def test_a_name_that_went_over_to_another_hub(self):
        def rename(name, alias):
            self.assertIsNone(self.ev("bus.contact_requested", None, src="web", op="rename", name=name, alias=alias, channel="web",
                                      owner=True))
        rename(OTHER, "Marina")
        word = self.owner_says(f"To: Marina. {TEXT}")
        self.card("Yes", marker=self.asked("x"), question="To: Marina. Send?")
        self.press("r1", "Send", "To: Marina. Send?")
        rename(OTHER, "Vera")
        rename(CONTACT, "Marina")
        self.refused(self.send(text=TEXT, owner_words=word), OTHER)
        self.refused(self.send(text="Yes"), OTHER)
        self.assertIsNone(self.send(contact=OTHER, text=TEXT, owner_words=word)[1])   # the hub he meant, whatever it is called now
        self.assertIsNone(self.send(contact=OTHER, text="Yes")[1])

    def test_words_typed_before_the_gate_was_on_or_added_to_since(self):
        word = self.owner_says(f"To: {CONTACT}. {TEXT}")
        self.st["messages"][word]["text"] += "\nNot yet"
        self.refused(self.send(text=TEXT, owner_words=word), "cannot tell which hub")
        self.ev("core.started", None, src="core", bus_verbatim=1)
        word = self.owner_says(f"To: {CONTACT}. {TEXT}")
        self.assertNotIn("bus_word", self.st["messages"][word])   # off: the state is as it was
        self.ev("core.started", None, src="core", **self.MARK)
        self.refused(self.send(text=TEXT, owner_words=word), "cannot tell which hub")

    def test_a_press_after_it_on_a_form_asked_before(self):
        self.card(TEXT, marker=self.asked(TEXT))
        self.swap()
        self.press("r1", "Send")
        self.refused(self.send(text=TEXT), "changed since his word")
        self.card(TEXT, rid="r2", marker=self.to_liaison("a note", sender="api"))
        self.press("r2", "Send")
        self.assertIsNone(self.send(text=TEXT)[1])


class AsShown(gate.Stand, unittest.TestCase):
    """What he saw is what goes."""

    def test_words_inside_a_label_of_the_core(self):
        self.card("We agree [hub:m12 only if the price stays fixed].", marker=self.asked("x"))
        self.press("r1", "Send")
        for sent in ("We agree.", "We agree [hub:m12 only if the price stays fixed]."):
            self.refused(self.send(text=sent), "label of the core")

    def test_a_sessions_words_with_a_label_go_by_reference_as_written(self):
        text = "See [hub:m12] for the list"   # by reference nothing is taken off: what he saw is what goes
        m = self.to_liaison(text, bus_to=CONTACT, bus_to_via="local")
        self.card(text, marker=m)
        self.press("r1", "Send")
        self.assertEqual(self.send(text_from=m)[0]["text"], text)

    def test_quotes_in_quotes_are_no_label(self):
        self.card("«\"Agreed\"»", marker=self.asked("x"))
        self.press("r1", "Send")
        self.assertIsNone(self.send(text="\"Agreed\"")[1])

    def test_a_character_that_changes_nothing_is_a_hidden_one(self):
        code = "".join(c + chr(0xE0100 + n) for n, c in enumerate("The cart"))   # a byte after each letter
        for text, named in ((code, "U+E0100"), ("ok\ufe0f", "U+FE0F"), ("a \ufe0fb", "U+FE0F"), ("1\ufe012", "U+FE01"), ("a\u200db", "U+200D"),
                            ("1\u200c2", "U+200C"), ("a\u2065b", "U+2065"), ("\u6f22\u200d\u5b57", "U+200D"), ("\u2014\u200cb", "U+200C"), ("a\ufff0b\ufff8", "U+FFF0, U+FFF8"),
                            ("\u26a0\ufe0f\ufe0f", "U+FE0F")):
            with self.subTest(text=ascii(text)):
                self.assertEqual(busgate._hidden(text).split(", ")[:named.count(",") + 1], named.split(", "))

    def test_an_emoji_and_a_script_that_joins_letters_are_not(self):
        heart, woman, laptop = "\u2764\ufe0f\u200d\U0001f525", "\U0001f469\U0001f3fd\u200d\U0001f4bb", "\U0001f469\u200d\U0001f4bb"
        for text in (heart, woman, laptop, "1\ufe0f\u20e3 #\ufe0f\u20e3", "\u2139\ufe0f \u26a0\ufe0f \u2714\ufe0e", "\u00a9\ufe0f",
                     "\U0001f3f4\u200d\u2620\ufe0f", "\u0645\u06cc\u200c\u0631\u0648\u062f", "\u0915\u094d\u200d\u0937",
                     "PDF\u200c\u0647\u0627", "\u06f2\u06f0\u200c\u0633\u0627\u0644\u0647",
                     "\u845b\U000e0100", "\u6f22\ufe00", "\U00020bb7"):
            with self.subTest(text=ascii(text)):
                self.assertEqual(busgate._hidden(text), "")


if __name__ == "__main__":
    unittest.main()
