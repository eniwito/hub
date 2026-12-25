"""A command that would delete the hub itself is refused (hooks/deny_hint.py calls it).

A variable set in one Bash call is gone in the next: a session makes a temporary HUB_STATE_DIR, removes "$HUB_STATE_DIR"
in another call, and that is the live hub. This catches the mistake, not an intent: the command is split into simple ones and
a word is read only as `$X`/`${X}` of the session's environment, `~` and a last `*`. Refused are `rm -r`, `find` with -delete
or -exec rm, `rsync --delete` into the folder, `mv` of it, PowerShell's `Remove-Item -Recurse` and `rd /s`, on the state or
the settings folder, a folder above them or a whole first-level folder of the state. Anything deeper passes.

Doubt is silence. A name the command itself sets (`X=…`, export, read, for; in `( … )` and as `X=$(…) command` too) is
unknown, after `source` or eval every name but HOME is; `X=1 rm "$X"` has the environment's X, as in the shell; after `cd` a relative
path is unknown. Not read: a script in quotes (`bash -c`, trap, `hub run`, `cmd /c`) or in a heredoc, what follows a quoted
`"#…"` in its line, xargs, functions' arguments, other `${…}` forms, a name set nowhere, braces and other wildcards, `timeout 5
rm`, `sudo -n rm`, `rm` without -r, `mv -t`, Move-Item, rsync's options after the folder, a find narrowed by -name, -mtime… or
with a second -exec, other languages. A link counts as the folder it leads to. Nothing is run or written here."""
import os
import re
import shlex

from platforms import current

# the operator with the rest of its line, then the body up to its end line (without one — to the end of the text)
HEREDOC = re.compile(r"(?<!<)<<-?[ \t]*(['\"]?)([A-Za-z_]\w*)\1([^\n]*)\n(?:(?:.*?\n)??[ \t]*\2[ \t]*(?=\n|$)|.*\Z)", re.S)
COMMENT = re.compile(r"(?:^|(?<=\s))#[^\n]*", re.M)
SEPARATORS = ";&|()\n"
ASSIGN = re.compile(r"(?:\$(?:env:)?)?(\w+)\+?=", re.I)
VARIABLE = re.compile(r"\$(?:env:)?(?:(\w+)|\{(?:env:)?(\w+)(?::?\?[^}]*)?\})", re.I)
REDIRECT = re.compile(r"\d*(?:>>?|<{1,3})(.*)", re.S)
LEADS = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "time", "sudo", "nohup", "command", "exec", "env"}
SETS = {"export", "read", "for", "local", "declare", "printf", "typeset", "readonly", "unset", "mapfile", "readarray", "getopts"}
CMDLETS = {"remove-item", "ri", "rd", "rmdir", "del", "erase", "rm"}
# find's words that leave the whole folder to its -delete
WIDE = {"-delete", "-mindepth", "-maxdepth", "-type", "-depth", "-xdev", "-mount", "-print", "-print0"}
HINT = ("Refused, nothing was run: this command would delete {what} — `{path}`. A variable set in an earlier Bash call is gone "
        "in this one: `$HUB_STATE_DIR` and `$HUB_CONFIG_DIR` are the live hub here. To clean up after yourself write the "
        "literal path of your temporary folder, or make it (`mktemp -d`) and remove it within one call.")


def simple(command, powershell):
    """The simple commands as lists of words without quotes, redirections and comments; a broken quote — ValueError."""
    lex = shlex.shlex(command, posix=True, punctuation_chars=SEPARATORS)
    lex.whitespace, lex.whitespace_split, lex.commenters = " \t\r", True, ""
    if powershell:
        lex.escape = ""   # `\` is a part of a path there
    words, skip, comment = [], False, False
    for word in [*lex, "\n"]:
        if word and not word.strip(SEPARATORS):
            comment = comment and "\n" not in word
            if words:
                yield words
            words, skip = [], False
        elif comment or word.startswith("#"):
            comment = True
        elif skip:
            skip = False
        elif REDIRECT.fullmatch(word):
            skip = not REDIRECT.fullmatch(word).group(1)
        else:
            words.append(re.split(r"[<>]", word)[0])   # `path>/dev/null`


def split(command, powershell):
    text = HEREDOC.sub(r"\3\n", command.replace("\\\n", " "))
    try:
        return list(simple(text, powershell))
    except ValueError:   # an apostrophe in a comment
        return list(simple(COMMENT.sub("", text), powershell))


def find_targets(args):
    n = next((i for i, w in enumerate(args) if w[:1] in "-!"), len(args))
    runs = next((i for i, w in enumerate(args) if w in ("-exec", "-execdir")), len(args))
    tests = {w for w in args[n:runs] if w[:1] in "-!"}
    removes = "-delete" in tests or args[runs + 1:runs + 2] and args[runs + 1].split("/")[-1] == "rm"
    if not removes or tests - WIDE or "-type" in tests and ("-maxdepth" in tests or "l" in args[n:runs]):
        return []
    return args[:n] or ["."]


def rsync_targets(opts, rest):
    if len(rest) < 2 or not any(re.fullmatch(r"--del(ete(-\w+)?)?", o) for o in opts) \
            or any(re.fullmatch(r"--dry-run|-\w*n\w*", o) for o in opts) or re.match(r"[^/\\]{2,}:", rest[-1]):
        return []
    source, to = rest[-2:]   # `src/` — into the folder itself, `src` — into a folder of that name in it
    return [to if source.endswith("/") else to + "/" + source.rsplit("/", 1)[-1]]


def targets(words, powershell):
    """The words of a simple command that name what it deletes whole."""
    name, args = re.split(r"[/\\]", words[0])[-1].lower(), words[1:]
    opts, rest = [w for w in args if w.startswith("-")], [w for w in args if not w.startswith("-")]
    if powershell and name in CMDLETS:
        gone = any(re.match(r"-r|/s$", w, re.I) for w in args)
        return [p for w in rest if not re.fullmatch(r"/\w", w) for p in w.split(",") if p] if gone else []
    if name == "rm":
        return rest if any(re.fullmatch(r"-\w*[rR]\w*|--recursive", o) for o in opts) else []
    if name == "find":
        return find_targets(args)
    if name == "rsync":
        return rsync_targets(opts, rest)
    if name == "mv" and not any(re.match(r"-t|--target", o) for o in opts):
        return rest[:-1]
    return []


def expanded(word, unknown):
    """The word as a path, None — not known."""
    home = os.path.expanduser("~")
    env = {**os.environ, "HOME": home}   # PowerShell has its $HOME without the environment's
    names = [a or b for a, b in VARIABLE.findall(word)] + ["HOME"] * word.startswith("~")
    if any(n in unknown or n not in env for n in names) or re.search(r"[$`]", VARIABLE.sub("", word)):
        return None
    word = VARIABLE.sub(lambda m: env[m.group(1) or m.group(2)], word)
    if re.match(r"~(?=[/\\]|$)", word):
        word = home + word[1:]
    if word.endswith("/*") or word == "*":
        word = word[:-1] or "."
    if current.APP_OS == "windows":   # Git Bash writes C:\x as /c/x
        word = re.sub(r"^/([A-Za-z])(?=/|$)", r"\1:", word) + ("/" if re.fullmatch(r"/[A-Za-z]", word) else "")
    return word


def deleted(command, cwd, powershell=False):
    """The paths a command deletes whole, as far as its text tells."""
    unknown, moved = set(), False
    for words in split(command, powershell):
        while words and words[0] in LEADS:
            words = words[1:]
        n = next((i for i, w in enumerate(words) if not ASSIGN.match(w)), len(words))
        if n == len(words) or words[1:2] == ["="]:   # `X=1`; PowerShell's `$env:X = 1`
            unknown |= {re.sub(r"^\$(?:env:)?", "", w.split("=")[0].rstrip("+"), flags=re.I) for w in words}
            continue
        words = words[n:]
        if words[0] in SETS:   # `export X` keeps the value
            unknown |= {w.split("=")[0].rstrip("+") for w in words[1:] if "=" in w or words[0] != "export"}
        if words[0] in ("source", ".", "eval"):
            unknown |= set(os.environ) - {"HOME"}
        moved = moved or words[0].lower() in ("cd", "pushd", "popd", "set-location", "sl")
        for path in (expanded(w, unknown) for w in targets(words, powershell)):
            if path and (os.path.isabs(path) or not moved):
                yield os.path.join(cwd, path)


def forms(path):
    """The plain and the real path, comparable."""
    fold = str.casefold if current.CASE_BLIND else str
    return {fold(os.path.normcase(p)).rstrip(os.sep) for p in (os.path.abspath(path), os.path.realpath(path))}


def hub_folders():
    """(state folders, settings folders) of this hub and of the main one, by its mark too."""
    from core import instance, statemark
    state = os.environ.get("HUB_STATE_DIR")
    try:
        mark = statemark.default_state()
    except ValueError:   # not a text
        mark = None
    settings = os.environ.get("HUB_CONFIG_DIR"), instance.config_dir(state) if state else None, current.config_dir()
    return [{f for p in paths if p for f in forms(p)} for paths in ((state, mark, current.state_dir()), settings)]


def what(path, states, settings):
    for p in forms(path):
        for folders, name in ((states, "the hub's live state folder"), (settings, "the hub's settings folder")):
            if p in folders:
                return name
            if any(f.startswith(p + os.sep) for f in folders):
                return "a folder that holds " + name
        if os.path.dirname(p) in states and os.path.isdir(p):
            return "a whole folder of the hub's state"
    return None


def reason(command, cwd=None, powershell=False):
    """The refusal of a command that would delete the hub, or None."""
    try:
        paths = list(dict.fromkeys(deleted(command, cwd or os.getcwd(), powershell)))
        folders = hub_folders() if paths else None
        for path in paths:
            found = what(path, *folders)
            if found:
                return HINT.format(what=found, path=os.path.normpath(path))
    except Exception:  # noqa: BLE001 — a guess about a command must not break an ordinary one
        return None
    return None
