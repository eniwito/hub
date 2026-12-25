// Why the queue above the input field stands at a free session: a hub restart waits, and the core keeps new turns back for
// a few minutes (core/restart.py; `held_until` of the message's record, core/snapcut.py). No DOM: tests import it in Node.

// until when (seconds) the hold keeps any of these messages, 0 — none; a period that has passed is no reason any more
export const heldUntil = (list, recordOf, now) =>
  list.reduce((max, it) => { const end = Number(recordOf(it)?.held_until) || 0; return end > now ? Math.max(max, end) : max; }, 0);
