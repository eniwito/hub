"""What the hub installed from git comes back by itself: plugins, skill set entries and module sources of hub.json whose
commit folder is gone or damaged (a state folder put together from a backup, a hub moved to another machine, a temp
cleaner). Once at the start of the core (bin/hub-up), not on a session's way:

- `at_start` looks first (codestore.damage: sizes and times, a hash only where they differ) — a whole hub costs no process;
- what is broken is unpacked again from the source's own clone before hubd starts: no network, HEAL_WAIT at most;
- a commit the clone does not have is downloaded in the background, exactly that commit; hubd reads the sets and modules
  again by itself (daemon.CATALOG_EVERY), and a plugin's process is asked for. One try per start of the hub.

hub.json is only read: the same commits, rights and versions. A record without a commit or with a path outside the store
(the owner's own folder) is not touched. How a changed folder is put right is codestore.Store.unpack's business, as in a
reinstall: a plugin's own data stays. The connected catalogs heal in their own pass (core/marketplaces.lost)."""
import os
import re
import subprocess
import sys

import platforms
from core import catalog, codestore, marketplace

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAL_WAIT = 20   # the start waits for the local unpacking no longer: with private.BOOT_WAIT below update.TRIAL_WINDOW


def _plugin(store, x):
    """(url, commit, part) of an extension or a skill set entry whose path is its commit's folder in the store, or None."""
    from core import mpinstall
    url, commit, path, entry = mpinstall.url_of(x.get("source")), x.get("commit"), x.get("path"), x.get("entry")
    if not isinstance(path, str) or not path or not codestore.COMMIT.fullmatch(str(commit)):
        return None
    part = None
    if x.get("plugin"):
        if not isinstance(entry, str) or not entry or os.path.basename(entry) != entry:
            return None
        part = (x.get("subdir"), entry)
    # hub.json keeps a GitHub source as owner/repo, the store tells folders by the address as it was: with .git or without
    for u in (url, re.sub(r"\.git$", "", url), x.get("market_source")):
        if u and isinstance(u, str) and codestore._inside(store.commit_dir(u, commit, part), codestore._forms(path)):
            return u, commit, part
    return None


def _plugins(state_dir, cfg):
    exts, sets, store = cfg.get("extensions"), cfg.get("sets"), marketplace.plugins_store(state_dir)
    rows = [(f"ext:{k}", x) for k, x in (exts.items() if isinstance(exts, dict) else ())]
    rows += [(x.get("entry") or x.get("name"), x) for x in (sets if isinstance(sets, list) else ()) if isinstance(x, dict)]
    for label, x in rows:
        got = _plugin(store, x) if isinstance(x, dict) else None
        if got:
            yield (str(label), store, *got)


def _modules(state_dir, cfg):
    from core import modsrc, modules
    store = modsrc._store(state_dir)
    for s in modules.settings(cfg).get("sources") or []:
        url, commit = (s.get("git"), str(s.get("commit"))) if isinstance(s, dict) else (None, "")
        if isinstance(url, str) and url and codestore.COMMIT.fullmatch(commit):
            yield url, store, url, commit, None


def installed(state_dir, cfg):
    """{folder: ([labels], store, url, commit, part)} — what hub.json has at a commit in the hub's own stores; two plugins
    of one repository at one commit share the folder."""
    out = {}
    for label, *row in (*_plugins(state_dir, cfg), *_modules(state_dir, cfg)):
        out.setdefault(row[0].commit_dir(*row[1:]), ([], *row))[0].append(label)
    return out


def _damage(store, url, commit, part):
    """What of the commit's own files is wrong, or None. A file more in a plugin's folder (its venv, a script it wrote)
    is no loss: without this every start would delete it, as a reinstall does."""
    return codestore.Store(store.state_dir, store.root, limits=store.limits, fix=store.fix).damage(url, commit, part)


def broken(state_dir, cfg):
    """{folder: installed()'s record} whose files are not the commit's."""
    return {f: r for f, r in installed(state_dir, cfg).items() if _damage(*r[1:]) is not None}


def _settings(state_dir):
    cfg = catalog.read_settings(catalog.config_path(state_dir))
    return cfg if isinstance(cfg, dict) else {}


def heal(state_dir, network=False, say=print):
    """Unpack the broken folders again -> [(label, the folder was gone)]. network — download a commit the clone lacks; without it such
    a one is left. One that fails does not hold the others."""
    done = []
    for folder in broken(state_dir, _settings(state_dir)):
        try:
            done += _heal(state_dir, folder, network, say)
        except Exception as e:  # noqa: BLE001 — someone's repository or a full disk: the rest is still put right
            say(f"installed code: {codestore.shown(folder)}: not restored — {e}")
    return done


def _heal(state_dir, folder, network, say):
    """One folder, by hub.json as it is under the store's lock: an update or a removal may have come in between."""
    row = installed(state_dir, _settings(state_dir)).get(folder)
    if row is None:
        return []
    labels, store, url, commit, part = row
    with store.busy():
        why, gone = _damage(store, url, commit, part), not os.path.isdir(folder)
        if why is None or folder not in installed(state_dir, _settings(state_dir)):
            return []
        have = marketplace._have(store.git_dir(url), commit)
        if not have and not network:
            return []
        try:
            marketplace.pin(store, url, commit)
            store.unpack(url, commit, part)
        except RuntimeError:
            if not (have and network):
                raise
            codestore.remove(store.git_dir(url))   # the commit is there, its files are not: the clone anew
            marketplace.pin(store, url, commit)
            store.unpack(url, commit, part)
    say(f"installed code: {codestore.shown(', '.join(labels))}: restored at {commit[:12]} ({why})")
    return [(x, gone) for x in labels]


def _command(state_dir, step):
    env = {k: v for k, v in os.environ.items() if k not in ("HUB_SESSION", "HUB_EXTENSION", "HUB_MODULE")}
    utf8 = ["-X", "utf8"] if sys.flags.utf8_mode else []
    return [sys.executable, *utf8, "-m", "core.storeheal", step], {
        "env": {**env, "HUB_STATE_DIR": state_dir, "PYTHONPATH": REPO}, "stdin": subprocess.DEVNULL, "cwd": REPO,
        **platforms.current.no_terminal()}


def at_start(state_dir, say):
    """hub-up, before hubd. Never raises: the hub matters more."""
    try:
        if not broken(state_dir, _settings(state_dir)):
            return
        cmd, kw = _command(state_dir, "local")
        try:
            r = platforms.current.run(cmd, HEAL_WAIT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                      encoding="utf-8", errors="replace", **kw)
            for line in r.stdout.splitlines()[-20:]:
                say(line)
        except subprocess.TimeoutExpired:
            say(f"installed code: not restored within {HEAL_WAIT} s — going on in the background")
        left = broken(state_dir, _settings(state_dir))
        if left:
            say(f"installed code: downloading in the background — "
                f"{', '.join(codestore.shown(x) for r in left.values() for x in r[0])}")
            cmd, kw = _command(state_dir, "network")
            subprocess.Popen(cmd, **kw)
    except Exception as e:  # noqa: BLE001
        say(f"installed code: not checked — {e}")


def main(state_dir, step):
    done = heal(state_dir, network=step == "network")
    exts = _settings(state_dir).get("extensions") or {}
    # hub-up starts no process without a folder, and one of a damaged folder runs already when the download ends
    parts = [x for x, gone in done if (gone or step == "network") and x.startswith("ext:") and
             (exts.get(x[4:]) or {}).get("run") and not exts[x[4:]].get("disabled")]
    if parts:
        from core import spool
        spool.put(os.path.join(state_dir, "spool"), "hub.restart_requested", None,
                  {"parts": parts, "channel": "cli", "owner": True, "source": "storeheal"}, src="storeheal")


if __name__ == "__main__":
    main(os.environ["HUB_STATE_DIR"], sys.argv[1])
