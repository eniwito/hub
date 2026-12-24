"""The text of a question card in the chat: the question, then what each option does. A question the core marked `plain`
(a form whose «Send» lets its text go to another hub, core/busgate.py) goes as it is written: no Markdown and no links of
the bot, so what he reads is what he approves. The answer of such a card says it was shown so (bot.answer)."""
import html

from core import i18n
from modules.telegram import fmt


def is_plain(questions):
    return bool(questions) and all(q.get("plain") is True for q in questions)


def question(q, more):
    """What the first message says: the question, and under it more (the files that are gone)."""
    said = q.get("question", "") + ("\n\n" + more if more else "")
    return fmt.AsWritten(said) if q.get("plain") else said


def whole(name, q, said, link, buttons_only):
    """The card with the descriptions, as HTML; link — html → html with the links of a message to the owner."""
    word = fmt.as_written if q.get("plain") else fmt._inline
    text = word if q.get("plain") else lambda t: link(word(t))
    opts = "\n".join(f"• <b>{word(o.get('label', ''))}</b> — {text(o['description'])}"
                     for o in q.get("options") or [] if o.get("description"))
    return (i18n.t("telegram.asks", name=f"<b>{html.escape(name)}</b>") + f"\n{text(said)}\n\n{opts}\n\n"
            + ("<i>" + i18n.t("telegram.ask_multi_hint") + " </i>" if q.get("multiSelect") else "")
            + ("" if buttons_only else "<i>" + i18n.t("telegram.ask_own") + "</i>"))
