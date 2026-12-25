"""What the core itself writes into a direction's backlog (modules/directions), on the actions of the fold:

  board_decision        - `hub decided` in a direction's work: a file in decisions/;
  board_decision_revoke - `hub decided undo`: that file leaves the backlog;
  board_take            - an executor raised for a card (`hub task run ... --board TASK-N`, or the brief's TASK-N) has
                          its task: the card goes To Do -> In Progress, once per launch (minibacklog.start). Only with
                          hub.json board.start_cards (starts_cards); off, neither the file nor the journal changes.

Each write runs in a thread of its own: the backlog lock is held by a session's command, and the core does not wait for
it. A failed write is a line in the log: it stops neither the core nor the executor. An action belongs to the event that
gave it and is not repeated by a later fold (a restart, a rotation), so a card the lead puts back into To Do stays there
until the next launch. What a thread did comes back to the tick (tick below): only the core's loop writes the journal."""
import collections
import os
import threading
import time

from core import board

STOP_WAIT = 2    # s: a stopping core waits this long for the cards on their way
LOCK_WAIT = 30   # s: a session's backlog command holds the lock for milliseconds; past this the card is left as it is


def _run(hub, name, work):
    hub.writers = [t for t in getattr(hub, "writers", []) if t.is_alive()]
    hub.writers.append(threading.Thread(target=work, name=name, daemon=True))
    hub.writers[-1].start()


def _folder(hub, slug):
    from modules.directions import direction
    return direction.path_of(slug, direction.root(state=hub.state_dir))


def _decision(hub, action):
    def write():
        try:
            from modules.directions import direction
            direction.record_decision(_folder(hub, action["slug"]), action["seq"], action["text"], action["by"],
                                      action["ts"])
        except Exception as e:  # noqa: BLE001 — a write must not crash the core
            print(f"hubd: decision #{action.get('seq')} to backlog {action.get('slug')}: {e!r}", flush=True)
    _run(hub, f"decision-{action.get('seq')}", write)


def _revoke(hub, action):
    # the file of the same decision may still be on its way (its writer waits for the backlog lock): the drop goes after
    # it, or it would find nothing and the file would appear after the withdrawal
    pending = [t for t in getattr(hub, "writers", []) if t.name == f"decision-{action.get('seq')}"]

    def drop():
        for t in pending:
            t.join(30)
        try:
            from modules.directions import direction
            direction.drop_decision(_folder(hub, action["slug"]), action["seq"])
        except Exception as e:  # noqa: BLE001 — a write must not crash the core
            print(f"hubd: withdraw decision #{action.get('seq')} in backlog {action.get('slug')}: {e!r}", flush=True)
    _run(hub, f"decision-drop-{action.get('seq')}", drop)


def starts_cards(config):
    """hub.json `"board": {"start_cards": true}`; off by default, and anything but true is off."""
    section = config.get("board")
    return isinstance(section, dict) and section.get("start_cards") is True


def _take(hub, action):
    if not starts_cards(hub.config):
        return
    slug, card = action["slug"], action["card"]
    done = hub.__dict__.setdefault("cards_taken", collections.deque())   # filled by the threads, emptied by the tick

    def move():
        try:
            from modules.directions import minibacklog
            folder = _folder(hub, slug)
            if minibacklog.start(folder, card, timeout=LOCK_WAIT, late=lambda: "cards_closed" in hub.__dict__):
                # the folder's own name: a renamed direction's lead may keep the former one, the board's facts do not
                done.append({"slug": os.path.basename(folder), "card": card})
        except Exception as e:  # noqa: BLE001 — a board that cannot be written does not touch the executor
            print(f"hubd: card {card} of {slug} not moved to In Progress: {e!r}", flush=True)
    _run(hub, f"card-{slug}-{card}", move)


WRITES = {"board_decision": _decision, "board_decision_revoke": _revoke, "board_take": _take}


def execute(hub, action):
    WRITES[action["do"]](hub, action)


def tick(hub):
    """The cards moved since the last tick, as facts: the board says the hub did it (board.card_edited)."""
    done = hub.__dict__.get("cards_taken")
    while done:
        hub.record("direction.card", None, {**done.popleft(), "fields": ["status"], "channel": "core", "owner": False,
                                            "sender": board.CORE})


def _join(threads, seconds):
    end = time.monotonic() + seconds
    for t in threads:
        t.join(max(0, end - time.monotonic()))


def finish(hub):
    """The core stops: a card moved just now gets its fact before the last snapshot (nobody would say who moved it). A
    write still waiting for the lock is called off, and its card stays in To Do."""
    writers = [t for t in getattr(hub, "writers", []) if t.name.startswith("card-")]
    _join(writers, STOP_WAIT)
    hub.cards_closed = True
    _join(writers, STOP_WAIT / 10)   # one that got the lock right before that finishes its write
    try:
        tick(hub)
    except Exception as e:  # noqa: BLE001 — it does not hold up the stop and the snapshot
        print(f"hubd: board cards at stop: {e!r}", flush=True)
