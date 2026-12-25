"""The arguments cmd.exe cut on the way to `hub` (and to the nested `claude`): put back whole, or the command refused.

A .cmd is run by cmd.exe, and cmd.exe reads its command line up to the first line break: `hub.cmd send maps "a<newline>b"`
from Git Bash, PowerShell, Python or Node reached the hub as "a", and the sender read "accepted". The whole call is
still there, in the command line of the cmd.exe that waits for us. It is used only when it proves the cut: what came
is the beginning of what was sent. A cut that is proven but cannot be put back ends the command with code 2. Anything
else goes on as it came. Everything but `_line` is text work, the same on any OS (tests/test_windows_argv.py).
"""
import os
import re
import subprocess
import sys

CMD = re.compile(r'\s*(?:"[^"]*\\cmd(?:\.exe)?"|(?:[^\s"]*\\)?cmd(?:\.exe)?)\s+(?:/(?!c)\S+\s+)*/c\s*(.*)', re.I | re.S)
NAME = re.compile(r"(?:.*[\\/])?(hub|claude|hub-[^\\/]+?)(\.cmd)?", re.I | re.S)   # hub-<name>.cmd: a second hub's
DROPPED = re.compile(r"[\r\n][\s\"]*[^\s\"]")   # a line break with something after it
SIGNS = re.compile(r"[&|<>]")
REFUSED = ("cmd.exe cuts this command {where}, so its text does not arrive whole; nothing was done. Give the text through "
           "stdin or a file (hub send <to> --file PATH, claude -p < PATH).")

AT_SIGN = "at an `&`, `|`, `<` or `>` after a quote"


def split(line):
    """A command line -> (its arguments as a C program gets them, whether a quote is left open, where the last
    argument starts, the line with what is in quotes taken out)."""
    out, cur, quoted, i, start, bare = [], None, False, 0, 0, ""
    while i < len(line):
        c = line[i]
        if c in " \t" and not quoted:
            if cur is not None:
                out.append(cur)
            cur, i, bare = None, i + 1, bare + c
            continue
        if cur is None:
            cur, start = "", i
        run = len(line[i:]) - len(line[i:].lstrip("\\"))
        if line[i + run:i + run + 1] == '"':
            cur += "\\" * (run // 2)
            i += run + 1
            if run % 2:
                cur += '"'
            elif quoted and line[i:i + 1] == '"':   # "" inside quotes is a quote
                cur, i = cur + '"', i + 1
            else:
                quoted = not quoted
                bare += '"'
        else:
            got = line[i:i + run] or c
            cur, i = cur + got, i + len(got)
            bare += "" if quoted else got
    return (out if cur is None else out + [cur]), quoted, start, bare


def _begins(came, sent):
    """What came is the beginning of what was sent: whole arguments, the last one perhaps cut."""
    n = len(came)
    return bool(n) and n <= len(sent) and came[:-1] == sent[:n - 1] and sent[n - 1].startswith(came[-1])


def _outside(line):
    """The line without what is in quotes as cmd counts them (each `"` opens or closes)."""
    return re.sub(r'"[^"]*(?:"|$)', "", line)


def _ours(came, sent):
    """The match of NAME if the line starts our .cmd. Another's hub-<something>.cmd counts only if it passed its
    arguments on as they were."""
    m = NAME.fullmatch(sent[0]) if sent else None
    return m if m and (m[1].lower() in ("hub", "claude") or _begins(came, sent[1:])) else None


def _in_arguments(came, sent, head):
    """The line of cmd.exe starts our .cmd (sent: its words), and the line break is in its arguments: head, the line up
    to the break, has a quote open there. Outside quotes it may be a shell string of several commands: `hub ...` is left
    alone; with the .cmd named and the last argument not closed by a quote it may as well be a program's text (Python
    gives no quotes to one without a space, Windows PowerShell does not escape those in it). A lone word is no text."""
    m = _ours(came, sent)
    _, opened, _, _ = split(head)
    if not m or re.search(r"[&|]" if opened else r"[&|<>]", _outside(head)):
        return False
    return opened or bool(m[2]) and len(came) > 1 and not head.rstrip().endswith('"')


def _taken(came, sent, tail, line, head):
    """cmd took an `&`, `|`, `<` or `>` of the text for its own: it stands outside quotes as cmd counts them (an escaped
    quote closes them too) and inside them for the program that wrote the line. Not when it came all the same (`^&`)."""
    if split(line)[1]:   # a quote open to the end: not a line a program wrote
        return False
    if tail and re.search(tail + r"\s*[&|]", head):
        return True
    more = len(SIGNS.findall(_outside(head))) > len(SIGNS.findall(split(head)[3]))
    plain = [[a.replace("^", "") for a in words] for words in (came, sent[1:])]
    return more and bool(_ours(came, sent)) and plain[0] != plain[1]


def _back(came, sent, bare, head):
    """The arguments as they were sent, or None: only when what came begins them, every line break is inside quotes and
    no syntax of cmd stands outside them (the rest of the line is then arguments and nothing else)."""
    if not _begins(came, sent[1:]) or re.search(r"[\r\n]\s*\S|[&|<>^]", bare) or re.search(r"[&|<>^]", _outside(head)):
        return None
    return [a.replace("\r\n", "\n") for a in sent[1:]]


def whole(came, own, parent):
    """came: the arguments that came; own: this process's command line; parent: that of the process that started it.
    -> None (nothing was cut, or nothing proves it), a list (the arguments as they were sent), or a str (the refusal)."""
    m = CMD.fullmatch(parent or "")
    if not m or not came:
        return None
    line = m[1]
    if line.startswith('"') and line.rstrip().endswith('"'):   # cmd takes off the outer quotes
        line = line.rstrip()[1:].removesuffix('"')
    _, opened, start, _ = split(own)
    tail = re.escape(own[start:].rstrip()) if opened else None   # the argument the cut left with an open quote
    sent, _, _, bare = split(line)
    head = re.split(r"[\r\n]", line)[0]
    if _taken(came, sent, tail, line, head):
        return REFUSED.format(where=AT_SIGN)
    if not DROPPED.search(line):
        return None
    if _in_arguments(came, sent, head):
        return _back(came, sent, bare, head) or REFUSED.format(where="at a line break")
    if tail and re.search(tail + r"[ \t]*[\r\n]", line):   # another .cmd that passed the cut on to us
        return REFUSED.format(where="at a line break")
    return None


def _line(pid):
    """(command line, parent pid) of a process of this user, read from the process itself; ("", 0) if it cannot be."""
    import ctypes
    from ctypes import wintypes
    kernel, nt = ctypes.WinDLL("kernel32"), ctypes.WinDLL("ntdll")
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    ask = nt.NtQueryInformationProcess
    ask.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p)
    handle = kernel.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return "", 0
    try:
        basic = (ctypes.c_void_p * 6)()   # PROCESS_BASIC_INFORMATION: the last field is the parent's pid
        text = ctypes.create_string_buffer(1 << 17)   # a UNICODE_STRING and its text, at most 64 KB
        if ask(handle, 0, basic, ctypes.sizeof(basic), None) or ask(handle, 60, text, len(text), None):
            return "", 0
        size = ctypes.c_ushort.from_buffer(text).value
        at = ctypes.c_void_p.from_buffer(text, ctypes.sizeof(ctypes.c_void_p)).value
        return (ctypes.string_at(at, size).decode("utf-16-le", "replace") if at else ""), basic[5] or 0
    finally:
        kernel.CloseHandle(handle)


def restore():
    """sys.argv (and orig_argv, which utf8_mode counts the interpreter's flags by) as the caller sent it; a cut that
    cannot be put back ends the command with code 2."""
    try:
        own, up = _line(os.getpid())
        parent, above = _line(up)
        if split(parent)[0][1:] == split(own)[0][1:]:   # python.exe of a venv starts the real one with the same words
            parent, above = _line(above)
        if re.search(r"/S /D /c", parent[:300]):   # the left side of a pipe: a cmd.exe of its own, with only that side
            parent, _ = _line(above)
        got = whole(sys.argv[1:], own, parent)
    except Exception:  # noqa: BLE001 — not read (a ctypes refusal is no ValueError) or not understood: nothing proves a
        return         # cut, and every command of the hub comes through here
    if isinstance(got, str):
        refuse(got)
    if got:
        sys.orig_argv[len(sys.orig_argv) - len(sys.argv) + 1:] = got
        sys.argv[1:] = got


def refuse(why):
    sys.stderr.write(why + "\n")
    sys.exit(2)


def passes(argv):
    """Before a program is started: a .cmd (npm's claude.cmd) would lose what stands after a line break, or after an
    `&` or `|` that cmd takes for its own (it counts an escaped quote of the text too), the denials that follow the text
    among it (hosts/nested/claude compose). It is refused; other programs get the line whole."""
    if not argv[0].lower().endswith((".cmd", ".bat")):
        return
    line = subprocess.list2cmdline(argv[1:])
    if DROPPED.search(line):
        refuse(REFUSED.format(where="at a line break"))
    if SIGNS.search(_outside(line)):
        refuse(REFUSED.format(where=AT_SIGN))
