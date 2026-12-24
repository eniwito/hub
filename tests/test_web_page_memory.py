"""What the page keeps and builds anew. It is redrawn about once a second while sessions work, and every node and string a
redraw makes is garbage until the browser collects it: a tab of a big hub left open for a day held a gigabyte of it. So a
redraw makes nothing nobody sees, and what the page keeps does not grow with the hub's size."""
import base64
import json
import os
import unittest

import tests  # noqa: F401
from tests.test_web_e2e import PageInChrome

ASLEEP = 40


class PageMemory(PageInChrome):
    def fleet(self):
        self.ev("session.requested", "hub", session_id="s-h", cwd="/h", kind="hub", channel="cli", owner=True)
        self.ev("session.started", "hub", session_id="s-h")
        for i in range(ASLEEP):
            n = f"old-{i}"
            self.ev("session.requested", n, session_id=f"s-{n}", cwd="/w", executor=True, raised_by="hub", about="old task")
            self.ev("session.started", n, session_id=f"s-{n}")
            self.ev("session.close_requested", n, retire=True)
            self.ev("session.exited", n, why="sleep")

    def test_the_folded_group_of_sleeping_sessions_builds_no_rows(self):
        self.fleet()
        nodes = "document.querySelectorAll('#list details.resting *').length"
        rows = "document.querySelectorAll('#list details.resting li[data-m]').length"
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/"}, {"until": "!!document.querySelector('#list details.resting')"},
                        {"eval": nodes}, {"eval": "document.querySelector('#list details.resting > summary').innerText"},
                        # a press opens it with its rows in the same step, not a frame later
                        {"eval": f"(document.querySelector('#list details.resting > summary').click(), {rows})"},
                        {"sleep": 300}, {"eval": f"[document.querySelector('#list details.resting').open, {rows}]"},
                        {"eval": f"(document.querySelector('#list details.resting > summary').click(), {rows})"},
                        {"sleep": 300}, {"eval": f"[document.querySelector('#list details.resting').open, {rows}]"},
                        # opened by something else than a press: the rows come too
                        {"eval": "(document.querySelector('#list details.resting').open = true, 1)"}, {"until": f"{rows} === {ASLEEP}"})
        self.assertLess(got[2]["eval"], 12)
        self.assertIn(str(ASLEEP), got[3]["eval"])
        self.assertEqual(got[4]["eval"], ASLEEP)
        self.assertEqual(got[6]["eval"], [True, ASLEEP])
        self.assertEqual(got[7]["eval"], 0)
        self.assertEqual(got[9]["eval"], [False, 0])
        self.assertTrue(got[-1]["until"])

    def test_a_feed_row_does_not_keep_the_icons_of_the_whole_hub(self):
        self.fleet()
        self.ev("turn.started", "hub", marker=None, prompt_head="x")
        self.ev("session.said", "hub", text="the answer")
        self.ev("turn.result", "hub", text="the answer")
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/"}, {"wait": "the answer", "ms": 15000},
                        {"eval": "import('/static/js/state.js').then((m) => { window.st = m; }), 1"}, {"until": "!!window.st"},
                        {"eval": "(() => { for (const s of st.S.snap.sessions) s.icon = '\U0001f4e6'; st.render(); return 1; })()"}, {"sleep": 200},
                        {"eval": "Math.max(...[...document.querySelectorAll('.feed-inner > *')].filter((n) => n.__built).map((n) => n.__built.length - n.outerHTML.length))"})
        self.assertLess(got[-1]["eval"], 60)

    HIDE = ("Object.defineProperty(document, 'hidden', { configurable: true, get: () => %s });"
            " Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => (document.hidden ? 'hidden' : 'visible') });"
            " document.dispatchEvent(new Event('visibilitychange', { bubbles: true })), 1")

    def chat(self, name, rows):
        self.ev("session.requested", name, session_id=f"s-{name}", cwd="/w", channel="cli", owner=True)
        self.ev("session.started", name, session_id=f"s-{name}")
        for i in range(rows):
            self.ev("turn.started", name, marker=None, prompt_head="x")
            self.ev("session.said", name, text=f"{name} answer {i}\n\n" + "a line of the answer\n\n" * 6)
            self.ev("turn.result", name, text=f"{name} answer {i}")

    def test_a_tab_in_the_background_draws_nothing_until_it_is_seen(self):
        self.chat("a", 2)
        count = ("(window.__made = 0, window.__mo = new MutationObserver((l) => { for (const m of l) window.__made += m.addedNodes.length; }),"
                 " window.__mo.observe(document.getElementById('app'), { subtree: true, childList: true }), 1)")
        self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a"}, {"wait": "a answer 1", "ms": 15000}, {"sleep": 500}, {"eval": self.HIDE % "true"}, {"eval": count})
        for i in range(5):
            self.ev("session.said", "a", text=f"written behind {i}")
        self.ev("permission.requested", "a", request_id="r1", tool="AskUserQuestion", interactive=True, input={
            "questions": [{"question": "Go ahead?", "options": [{"label": "Yes"}, {"label": "No"}]}]})
        got = self.page({"until": "document.title.startsWith('(1)')"}, {"sleep": 700}, {"eval": "window.__made"},   # the title speaks without the page
                        {"eval": self.HIDE % "false"}, {"until": "document.body.innerText.includes('written behind 4')"},
                        {"until": "!!document.querySelector('.ask-card')"})
        self.assertTrue(got[0]["until"])
        self.assertEqual(got[2]["eval"], 0)
        self.assertTrue(got[4]["until"] and got[5]["until"])

    def test_a_picture_kept_from_a_left_chat_does_not_keep_its_feed(self):
        self.chat("a", 2)
        self.chat("b", 1)
        shot = os.path.join(self.state, "shot.png")
        with open(shot, "wb") as f:
            f.write(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="))
        self.ev("owner.file", None, path=shot, caption="the picture", channel="session", owner=False, sender="a")
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a"}, {"until": "!!document.querySelector('.feed img')", "ms": 8000},
                        {"eval": "(window.__img = document.querySelector('.feed img'), window.__img.getRootNode() === document)"},
                        {"eval": "(location.hash = '#/s/b', 1)"}, {"until": "document.body.innerText.includes('b answer 0')"},
                        {"until": "window.__img.parentNode === null", "ms": 4000},
                        {"eval": "(location.hash = '#/s/a', 1)"}, {"until": "document.querySelector('.feed img') === window.__img", "ms": 4000})
        self.assertTrue(got[2]["eval"])
        self.assertTrue(got[5]["until"], "the picture still holds the rows it stood in")
        self.assertTrue(got[7]["until"], "going back loaded the picture anew")

    def test_a_page_loaded_anew_hours_later_returns_to_the_row_that_was_read(self):
        self.chat("a", 12)
        top = ("(() => { const f = document.querySelector('main .feed'), t = f.getBoundingClientRect().top;"
               " const n = [...f.querySelectorAll('[data-key]')].find((x) => x.getBoundingClientRect().bottom > t + 1);"
               " return [n.dataset.key, Math.round(n.getBoundingClientRect().top - t)]; })()")
        up = ("(() => { const f = document.querySelector('main .feed'); f.dispatchEvent(new WheelEvent('wheel', { deltaY: -900, bubbles: true }));"
              " f.scrollTop = Math.round(f.scrollHeight * 0.4); return 1; })()")
        url = f"http://127.0.0.1:{self.port}/#/s/a"
        was = self.page({"go": url}, {"wait": "a answer 11", "ms": 15000}, {"sleep": 600}, {"eval": up}, {"sleep": 700}, {"eval": top},
                        {"eval": "(() => { const v = JSON.parse(sessionStorage.getItem('hub.scroll')); v.ts -= 7200000;"
                                 " window.addEventListener('pagehide', () => sessionStorage.setItem('hub.scroll', JSON.stringify(v))); return v.key; })()"})
        for i in range(3):   # the chat went on meanwhile: the distance from its bottom is another place now
            self.ev("session.said", "a", text=f"later {i}\n\n" + "one more line\n\n" * 8)
        got = self.page({"eval": "(location.reload(), 1)"}, {"sleep": 800}, {"until": "document.body.innerText.includes('later 2')"}, {"sleep": 1200}, {"eval": top})
        self.assertEqual(got[-1]["eval"][0], was[5]["eval"][0])
        self.assertLess(abs(got[-1]["eval"][1] - was[5]["eval"][1]), 4)

    # the reader's place: the row at the top of the window and its offset
    TOP = ("(() => { const f = document.querySelector('main .feed'), t = f.getBoundingClientRect().top;"
           " const n = [...f.querySelectorAll('[data-key]')].find((x) => x.getBoundingClientRect().bottom > t + 1);"
           " return [n.dataset.key, Math.round(n.getBoundingClientRect().top - t)]; })()")

    def reopened(self, name, place):
        """The page opened anew with the place kept two hours ago."""
        keep = "sessionStorage.setItem('hub.scroll', JSON.stringify({...%s, name: '%s', ts: Date.now() - 7200000}))" % (place, name)
        return self.page({"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/s/{name}", "init": keep}, {"until": "!!document.querySelector('.feed [data-key]')", "ms": 8000},
                         {"sleep": 2500}, {"eval": self.TOP}, {"eval": "document.querySelectorAll('.feed [data-key]').length"})

    def test_the_place_is_found_in_the_past_that_is_not_loaded(self):
        self.ev("session.requested", "a", session_id="s-a", cwd="/w", channel="cli", owner=True)
        self.ev("session.started", "a", session_id="s-a")
        seqs = [self.j.append("message.received", None, {"to": "a", "text": f"word {i}", "channel": "web", "owner": True})["seq"] for i in range(520)]
        for i in seqs:
            self.ev("turn.started", "a", marker=f"m{i}", prompt_head="x")
        got = self.reopened("a", "{gap: 90000, key: '%dinm%d', y: -5}" % (seqs[-300], seqs[-300]))
        self.assertEqual(got[4]["eval"][0], f"{seqs[-300]}inm{seqs[-300]}", got)
        self.assertGreater(got[5]["eval"], 200)   # the first window of the feed is 150 rows

    BEHIND = HIDE % "window.__behind !== false"

    def long_chat(self, n):
        self.ev("session.requested", "a", session_id="s-a", cwd="/w", channel="cli", owner=True)
        self.ev("session.started", "a", session_id="s-a")
        return self.words(n)

    def words(self, n, what="word"):
        seqs = [self.j.append("message.received", None, {"to": "a", "text": f"{what} {i}", "channel": "web", "owner": True})["seq"] for i in range(n)]
        for i in seqs:
            self.ev("turn.started", "a", marker=f"m{i}", prompt_head="x")
        return [f"{i}inm{i}" for i in seqs]

    def reopened_behind(self, key, gap):
        """The same by the browser itself, with the tab in the background: it is drawn there, and the place is found there."""
        keep = "sessionStorage.setItem('hub.scroll', JSON.stringify({gap: %d, key: '%s', y: -5, name: 'a', ts: Date.now() - 7200000}))" % (gap, key)
        got = self.page({"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/s/a", "init": f"{keep}; {self.BEHIND}"},
                        {"until": "!!document.querySelector('.feed .row[data-key]')", "ms": 20000},
                        {"until": f"!!document.querySelector('main .feed .row[data-key]') && {self.TOP}[0] === '{key}'", "ms": 20000},
                        {"eval": "(window.__behind = false, document.dispatchEvent(new Event('visibilitychange', { bubbles: true })), 1)"},
                        {"sleep": 600}, {"eval": self.TOP})
        self.assertTrue(got[2]["until"], "the feed is not drawn")
        self.assertTrue(got[3]["until"], "the place is not found")
        self.assertEqual(got[-1]["eval"], [key, -5])

    def test_a_tab_reloaded_behind_draws_its_feed_with_a_question_open(self):
        # the question's card is there before the feed: it is not the feed, after which a tab behind draws nothing
        keys = self.long_chat(60)
        self.ev("permission.requested", "a", request_id="r1", tool="AskUserQuestion", interactive=True,
                input={"questions": [{"question": "Which one?", "options": [{"label": "One"}, {"label": "Two"}]}]})
        self.reopened_behind(keys[20], 900)

    def test_a_tab_reloaded_behind_finds_the_place_in_the_past(self):
        self.reopened_behind(self.long_chat(520)[-300], 90000)

    def test_the_place_stays_when_more_came_than_the_page_is_given(self):
        # the page was cut off while the owner read higher up; what came meanwhile puts the feed in anew with its last rows only
        from core import history, journal, reducer
        self.long_chat(60)
        journal.rotate(self.state, reducer.fold(reducer.empty(), journal.read(self.j.path)), keep=2, per_session=60)   # the past is read from the archive
        self.j = journal.Journal(self.j.path)
        history.History(self.state).build_all()
        cut = ("(() => { const f = window.fetch; window.fetch = async (u, ...a) => { while (window.__cut && String(u).includes('/api/timeline')) await new Promise((r) => setTimeout(r, 50));"
               " return f(u, ...a); }; window.__cut = true; return 1; })()")
        up = ("(() => { const f = document.querySelector('main .feed'); f.dispatchEvent(new WheelEvent('wheel', { deltaY: -900, bubbles: true }));"
              " f.scrollTop = Math.round(f.scrollHeight * 0.4); return 1; })()")
        was = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a"}, {"wait": "word 59", "ms": 40000}, {"sleep": 600}, {"eval": up}, {"sleep": 700}, {"eval": self.TOP}, {"eval": cut})[-2]["eval"]
        self.words(450, "meanwhile")
        # it comes in the middle of a flick: the place is where the flick has led
        flick = ("(() => { const f = document.querySelector('main .feed'); let i = 0; window.__cut = false;"
                 f" const t = setInterval(() => {{ f.scrollTop -= 4; if (++i > 20) {{ clearInterval(t); window.__was = {self.TOP}; }} }}, 50); return 1; }})()")
        got = self.page({"sleep": 700}, {"eval": self.TOP}, {"eval": flick}, {"until": "!!window.__was", "ms": 4000}, {"eval": "window.__was"},
                        {"until": "document.querySelector('main .feed').textContent.includes('meanwhile 449')", "ms": 25000},
                        {"until": f"{self.TOP}[0] === window.__was[0]", "ms": 25000}, {"sleep": 700}, {"eval": self.TOP})
        self.assertEqual(got[1]["eval"], was)
        was = got[4]["eval"]
        self.assertEqual(got[-1]["eval"][0], was[0])
        self.assertLessEqual(abs(got[-1]["eval"][1] - was[1]), 1)
        # and it lets go at once when the reader goes to an answer on the way there
        self.page({"eval": "import('/static/js/state.js').then((m) => { window.st = m; }), window.__cut = true, 1"}, {"until": "!!window.st"})
        self.words(400, "again")
        said = self.j.append("session.said", "a", {"text": "an answer in the middle"})["seq"]
        self.words(120, "again")
        late = "(() => { const f = window.fetch; window.fetch = async (u, ...a) => { if (String(u).includes('/api/history')) await new Promise((r) => setTimeout(r, 900)); return f(u, ...a); }; window.__cut = false; return 1; })()"
        got = self.page({"sleep": 700}, {"eval": late}, {"until": "document.querySelector('main .feed').textContent.includes('again 119')", "ms": 25000},
                        {"eval": f"(st.S.jumpAnswer({{ id: 'x' }}, {said}), 1)"}, {"sleep": 400}, {"eval": self.TOP}, {"sleep": 3500}, {"eval": self.TOP})
        self.assertTrue(got[2]["until"], got)
        self.assertNotEqual(got[-3]["eval"][0], was[0])
        self.assertEqual(got[-1]["eval"][0], got[-3]["eval"][0], "the reader was pulled back up")
        # the same while the redraw still waits for a mouse button to be let go
        was = got[-1]["eval"]
        self.page({"eval": "(window.__cut = true, 1)"})
        self.words(400, "more")
        said = self.j.append("session.said", "a", {"text": "one more answer"})["seq"]
        self.words(60, "more")
        press = "(document.querySelector('main .feed').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 })), window.__cut = false, 1)"
        got = self.page({"sleep": 700}, {"eval": press}, {"until": f"st.S.snap.timelines.a.some((x) => x.seq === {said})", "ms": 2500},
                        {"eval": f"(st.S.jumpAnswer({{ id: 'x' }}, {said}), document.dispatchEvent(new PointerEvent('pointerup', {{ bubbles: true }})), 1)"},
                        {"sleep": 1500}, {"eval": self.TOP}, {"sleep": 3500}, {"eval": self.TOP})
        self.assertNotEqual(got[-3]["eval"][0], was[0])
        self.assertEqual(got[-1]["eval"][0], got[-3]["eval"][0], "the reader was pulled back to the place before the jump")

    def test_the_place_wins_over_the_line_of_the_new(self):
        self.chat("a", 12)
        self.ev("owner.seen", "a", seq=self.j.seq)
        self.ev("turn.started", "a", marker=None, prompt_head="x")
        self.ev("session.said", "a", text="news\n\n" + "a line\n\n" * 30)
        self.ev("turn.result", "a", text="news")
        keys = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a"}, {"until": "!!document.querySelector('.feed [data-key]')", "ms": 8000}, {"sleep": 500},
                         {"eval": "[...document.querySelectorAll('.feed [data-key]')].map((n) => n.dataset.key)"})[-1]["eval"]
        got = self.reopened("a", "{gap: 1, key: '%s', y: -5}" % keys[2])
        self.assertEqual(got[4]["eval"], [keys[2], -5])

    def test_a_chat_read_at_its_line_of_the_new_opens_there_after_a_reload(self):
        # the page holds the feed at the line; read there with no scroll, it is the reading place once the chat is not new any more
        self.unread_session(more=2)
        gap = "(() => { const f = document.querySelector('main .feed'); return Math.round(f.scrollHeight - f.scrollTop - f.clientHeight); })()"
        was = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a", "feed": "full"}, {"until": "!!document.querySelector('.feed .row.newdiv')", "ms": 15000},
                        {"sleep": 900}, {"eval": self.TOP}, {"eval": gap})
        self.assertGreater(was[-1]["eval"], 100)
        self.ev("owner.seen", "a", seq=self.j.seq)
        got = self.page({"sleep": 700}, {"eval": "(location.reload(), 1)"}, {"sleep": 800}, {"until": "!!document.querySelector('.feed [data-key]')", "ms": 8000}, {"sleep": 1500},
                        {"eval": self.TOP}, {"eval": gap})
        self.assertGreater(got[-1]["eval"], 100, "the feed opened at its end")
        self.assertEqual(got[-2]["eval"][0], was[-2]["eval"][0])

    def test_leaving_the_chat_forgets_its_place(self):
        self.chat("a", 12)
        self.chat("b", 1)
        up = ("(() => { const f = document.querySelector('main .feed'); f.dispatchEvent(new WheelEvent('wheel', { deltaY: -900, bubbles: true }));"
              " f.scrollTop = 300; return 1; })()")
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a"}, {"wait": "a answer 11", "ms": 15000}, {"sleep": 600}, {"eval": up}, {"sleep": 600},
                        {"eval": "JSON.parse(sessionStorage.getItem('hub.scroll'))?.name || null"}, {"eval": "(location.hash = '#/s/b', 1)"}, {"sleep": 500},
                        {"eval": "sessionStorage.getItem('hub.scroll')"})
        self.assertEqual(got[5]["eval"], "a")
        self.assertIsNone(got[8].get("eval"))

    def test_a_row_that_got_shorter_stays_in_the_window(self):
        self.chat("a", 12)
        keys = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a"}, {"until": "!!document.querySelector('.feed [data-key]')", "ms": 8000}, {"sleep": 500},
                         {"eval": "[...document.querySelectorAll('.feed [data-key]')].map((n) => n.dataset.key)"})[-1]["eval"]
        self.assertEqual(self.reopened("a", "{gap: 1, key: '%s', y: -5000}" % keys[2])[4]["eval"][0], keys[2])

    def test_the_place_of_another_chat_is_not_kept_for_later(self):
        self.chat("a", 12)
        self.chat("b", 1)
        keep = "sessionStorage.setItem('hub.scroll', JSON.stringify({name: 'a', gap: 900, key: '1out', y: 0, ts: Date.now() - 7200000}))"
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/b", "init": keep}, {"wait": "b answer 0", "ms": 15000}, {"eval": "(location.hash = '#/s/a', 1)"},
                        {"wait": "a answer 11", "ms": 15000}, {"sleep": 600},
                        {"eval": "(() => { const f = document.querySelector('main .feed'); return Math.round(f.scrollHeight - f.scrollTop - f.clientHeight); })()"})
        self.assertLess(got[-1]["eval"], 5)

    def test_the_sleeping_group_folds_by_hand_with_its_session_open(self):
        self.fleet()
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/old-3"}, {"until": "document.querySelector('#list details.resting')?.open === true", "ms": 8000},
                        {"eval": "(document.querySelector('#list details.resting > summary').click(), 1)"}, {"sleep": 300},
                        {"eval": "document.querySelector('#list details.resting').open"},
                        {"eval": "(document.querySelector('#list details.resting > summary').click(), 1)"}, {"sleep": 300},
                        {"eval": "[document.querySelector('#list details.resting').open, document.querySelectorAll('#list details.resting li[data-m]').length]"})
        self.assertTrue(got[1]["until"])
        self.assertFalse(got[4]["eval"])
        self.assertEqual(got[7]["eval"], [True, ASLEEP])

    def test_the_heading_of_the_sleeping_group_keeps_the_focus(self):
        self.fleet()
        focus = "document.activeElement === document.querySelector('#list details.resting > summary')"
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/"}, {"until": "!!document.querySelector('#list details.resting')"},
                        {"eval": "(document.querySelector('#list details.resting > summary').focus(), document.activeElement.click(), 1)"}, {"eval": focus},
                        {"eval": "(document.activeElement.click(), 1)"}, {"eval": f"[{focus}, document.querySelector('#list details.resting').open]"})
        self.assertTrue(got[3]["eval"])
        self.assertEqual(got[5]["eval"], [True, False])

    def test_back_in_the_tab_what_came_meanwhile_stands_under_the_new_line(self):
        self.chat("a", 2)
        self.ev("owner.seen", "a", seq=self.j.seq)
        self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a"}, {"wait": "a answer 1", "ms": 15000}, {"sleep": 1500}, {"eval": self.HIDE % "true"}, {"sleep": 200})
        m = self.j.append("message.received", None, {"to": "a", "text": "a question", "channel": "web", "owner": True})
        self.ev("turn.started", "a", marker=f"m{m['seq']}", prompt_head="x")
        self.ev("session.said", "a", text="came behind")
        self.ev("turn.result", "a", text="came behind")
        got = self.page({"sleep": 1500}, {"eval": self.HIDE % "false"}, {"until": "document.body.innerText.includes('came behind')"},
                        {"until": "!!document.querySelector('.feed .row.newdiv')", "ms": 4000})
        self.assertTrue(got[2]["until"] and got[3]["until"])

    def test_a_plugin_gets_every_snapshot_in_the_background_too(self):
        self.chat("a", 1)
        self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a"}, {"wait": "a answer 0", "ms": 15000},
                  {"eval": "import('/static/js/ext.js').then((m) => m.registerBuiltIn('probe', '/', (hub) => hub.addSlot('sidebar.footer',"
                           " { id: 'probe', render: (root, snap) => { root.textContent = 'p'; window.__told = snap.sessions.find((s) => s.name === 'a').state; } }))), 1"},
                  {"eval": "import('/static/js/state.js').then((m) => m.render()), 1"}, {"until": "window.__told === 'idle'"}, {"eval": self.HIDE % "true"})
        self.ev("turn.started", "a", marker=None, prompt_head="x")
        self.assertTrue(self.page({"until": "window.__told === 'busy'", "ms": 5000})[0]["until"])

    def test_safari_takes_no_snapshots_for_the_dissolve_between_chats(self):
        """WebKit keeps the snapshots of a finished view transition: every move between chats stayed in the page's memory."""
        count = ("window.__vt = 0; { const f = document.startViewTransition; document.startViewTransition = function (...a) { window.__vt++; return f.apply(this, a); }; }"
                 " window.__fades = 0; { const f = Element.prototype.animate; Element.prototype.animate = function (...a) { if (this.matches('main')) window.__fades++; return f.apply(this, a); }; }")
        agent = "Object.defineProperty(navigator, 'userAgent', { configurable: true, get: () => 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/27.2 Mobile/15E148 Safari/604.1' });"
        self.chat("a", 1)
        self.chat("b", 1)
        for init, want in ((count, [2, 0]), (agent + count, [0, 2])):
            got = self.page({"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/s/a", "init": init}, {"wait": "a answer 0", "ms": 15000}, {"sleep": 500},
                            {"eval": "(location.hash = '#/s/b', 1)"}, {"wait": "b answer 0", "ms": 8000}, {"sleep": 400}, {"eval": "(location.hash = '#/s/a', 1)"},
                            {"wait": "a answer 0", "ms": 8000}, {"sleep": 400}, {"eval": "[window.__vt, window.__fades]"})
            self.assertEqual(got[-1]["eval"], want)
        # asked for less motion — neither; moves one right after another leave one fade; a wide window fades from the list's address too
        still = "{ const m = window.matchMedia; window.matchMedia = (q) => (/reduced-motion/.test(q) ? { matches: true, addEventListener() {} } : m.call(window, q)); }"
        go = "(async () => { for (const h of %s) { location.hash = h; await new Promise((r) => setTimeout(r, 30)); } window.__left = document.querySelector('main').getAnimations().length; })(), 1"
        many = json.dumps(["#/s/b", "#/s/a", "#/s/b", "#/s/a"])
        for init, want in ((agent + count + still, [0, 0, 0]), (agent + count, [0, 4, 1])):
            got = self.page({"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/s/a", "init": init}, {"wait": "a answer 0", "ms": 15000}, {"sleep": 500},
                            {"eval": go % many}, {"until": "window.__left !== undefined", "ms": 8000}, {"eval": "[window.__vt, window.__fades, window.__left]"})
            self.assertEqual(got[-1]["eval"], want)
        got = self.page({"go": "about:blank"}, {"size": [1300, 800]}, {"go": f"http://127.0.0.1:{self.port}/#/sessions", "init": agent + count}, {"until": "!!document.querySelector('#list .srow')", "ms": 8000},
                        {"sleep": 500}, {"eval": "(location.hash = '#/s/a', 1)"}, {"wait": "a answer 0", "ms": 8000}, {"eval": "window.__fades"})
        self.assertEqual(got[-1]["eval"], 1)


def load_tests(loader, standard, pattern):
    """Only its own tests: the page's class comes with the import, and its tests already run in test_web_e2e."""
    return unittest.TestSuite(PageMemory(n) for n in PageMemory.__dict__ if n.startswith("test"))
