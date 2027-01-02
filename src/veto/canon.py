"""Shell canonicaliser: turn what an agent wants to run into the plain commands the shell would execute.

Guards that read raw command text are easy to bypass (quote splitting, $IFS, variables, $(...), base64 | sh,
eval, bash -c ...). Veto parses the command with tree-sitter-bash and rebuilds every simple command as an argv
list, so rules and the model see `rm -rf /` however it was written. What can't be resolved statically is kept
and flagged instead of guessed.
"""
from __future__ import annotations

import base64
import binascii
import codecs
import os
import posixpath
import re
from dataclasses import dataclass, field

import tree_sitter_bash
from tree_sitter import Language, Node, Parser

_PARSER = Parser(Language(tree_sitter_bash.language()))
_MAX_DEPTH = 6
_MAX_COMMANDS = 400  # stop unrolling functions and loops here

SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish", "ash", "busybox"}
INTERPRETERS = SHELLS | {"python", "python3", "perl", "ruby", "node", "php", "pwsh", "powershell"}
# Words that run the rest of the line as a command.
WRAPPERS = {"sudo", "doas", "env", "nohup", "time", "nice", "ionice", "command", "builtin", "exec", "timeout",
            "stdbuf", "unbuffer", "chronic", "caffeinate", "watch", "strace", "su"}


class Cmd(list):
    """An argv list whose first word is the bare program name; `path` keeps it as written (./go.sh, sub/run)."""
    path = ""


@dataclass
class Canon:
    """The result: every simple command as an argv list, plus what we noticed on the way."""
    commands: list[list[str]] = field(default_factory=list)
    flags: set[str] = field(default_factory=set)
    redirects: list[tuple[str, str]] = field(default_factory=list)  # (operator, target)
    tucked: list[tuple[str, str]] = field(default_factory=list)     # redirects written behind a heredoc (cat <<E > f); kept apart, because the model was trained without them

    @property
    def text(self) -> str:
        return " ; ".join(" ".join(c) for c in self.commands)

    def names(self) -> list[str]:
        return [c[0] for c in self.commands if c]


class Redirect(tuple):
    """(operator, target), with the folder the shell is in at that point as .cwd"""
    cwd = None


def canonicalize(source: str, follow: bool = False, cwd: str | None = None) -> Canon:
    """follow: also work out $PWD, cd, mktemp -d, realpath and dirname, so a delete's target reads as the path the shell
    would use. Only the delete rule asks for it: the text the model reads stays as it was."""
    out = Canon()
    w = _Walker(out, follow=follow)
    w.run(source, {"PWD": cwd} if follow and cwd else {}, 0)
    # A function nobody called is still shown, with its arguments unresolved: it may be called later or exported.
    for name in [n for n, f in w.funcs.items() if not f[1]]:
        w.run(w.funcs[name][0], {}, 1)
    return out


class _Walker:
    def __init__(self, out: Canon, funcs: dict | None = None, calls: tuple = (), follow: bool = False):
        self.out = out
        self.follow = follow
        self.funcs = funcs if funcs is not None else {}  # name -> [body source, was it called]
        self.calls = calls  # functions being unrolled now, so recursion stops
        self.src = b""

    # ---- entry -------------------------------------------------------------------------------------
    def run(self, source: str, env: dict, depth: int) -> None:
        if depth > _MAX_DEPTH:
            self.out.flags.add("nesting_too_deep")
            return
        data = source.encode("utf-8", "surrogatepass")
        tree = _PARSER.parse(data)
        if tree.root_node.has_error:
            self.out.flags.add("parse_error")
        # Nodes hold offsets into their own source. Put the outer source back afterwards, or every command after an
        # eval / bash -c is read from the wrong text and disappears.
        outer, self.src = self.src, data
        try:
            self._stmt(tree.root_node, env, depth)
        finally:
            self.src = outer

    # ---- statements --------------------------------------------------------------------------------
    def _stmt(self, node: Node, env: dict, depth: int) -> None:
        t = node.type
        if t == "command":
            self._command(node, env, depth)
        elif t == "variable_assignment":
            name = node.child_by_field_name("name")
            value = node.child_by_field_name("value")
            if name is not None:
                env[self._txt(name)] = self._word(value, env, depth) if value is not None else ""
            if value is not None:
                self._substitutions(value, env, depth)
        elif t == "pipeline":
            self._pipeline(node, env, depth)
        elif t == "redirected_statement":
            body = node.child_by_field_name("body"); n, k = len(self.out.redirects), len(self.out.tucked)
            for ch in node.children:
                if ch is body:
                    continue
                self._redirect(ch, env, depth, body)
            mine = self.out.redirects[n:] + self.out.tucked[k:]
            if body is not None:
                self._stmt(body, env, depth)
            for hit in mine: hit.cwd = env.get("PWD")      # `cd x && cmd > f` is parsed as one body, so the folder is known only now
        elif t in ("function_definition",):
            self.out.flags.add("defines_function")
            name, body = node.child_by_field_name("name"), node.child_by_field_name("body")
            if name is not None and body is not None:
                old = self.funcs.get(self._txt(name))
                if old and not old[1]:
                    self.run(old[0], {}, depth + 1)  # redefined before any call: do not lose the first body
                self.funcs[self._txt(name)] = [self._txt(body), False]
            else:
                for ch in node.named_children:
                    self._stmt(ch, env, depth)
        elif t == "for_statement":
            self.out.flags.add("control_flow")
            self._for(node, env, depth)
        else:
            if t in ("if_statement", "for_statement", "while_statement", "case_statement", "c_style_for_statement"):
                self.out.flags.add("control_flow")
            if t == "subshell":
                self.out.flags.add("subshell")
                if self.follow:
                    env = dict(env)  # a cd in ( ... ) ends with it
            for ch in node.named_children:
                self._stmt(ch, env, depth)

    def _for(self, node: Node, env: dict, depth: int) -> None:
        """Run the body for each listed value, so `for h in a b; do scp f $h:; done` shows both hosts."""
        var, body = node.child_by_field_name("variable"), node.child_by_field_name("body")
        values = node.children_by_field_name("value")
        words: list[str] = []
        for v in values:
            self._substitutions(v, env, depth)
            w = self._word(v, env, depth)
            words.extend(w.split(EACH) if EACH in w else w.split() if self._splittable(v) and "$(" not in w else [w])
        if var is None or body is None:
            for ch in node.named_children:
                self._stmt(ch, env, depth)
            return
        for w in words or ["$" + self._txt(var)]:
            if len(self.out.commands) > _MAX_COMMANDS:
                self.out.flags.add("too_many_commands")
                break
            env[self._txt(var)] = w
            self._stmt(body, env, depth)

    def _call(self, argv: list[str], env: dict, depth: int) -> None:
        """Unroll a call to a function defined in this script, with its arguments filled in."""
        func = self.funcs[argv[0]]
        func[1] = True
        if len(self.out.commands) > _MAX_COMMANDS or depth >= _MAX_DEPTH:
            self.out.flags.add("too_many_commands")
            self.out.commands.append(argv)
            self.run(func[0], {}, min(depth, _MAX_DEPTH))
            return
        inner = {k: v for k, v in env.items() if not re.fullmatch(r"[0-9]+|[@*#]", k)}
        inner.update({str(i): a for i, a in enumerate(argv[1:], 1)})
        inner.update({"@": " ".join(argv[1:]), "*": " ".join(argv[1:]), "#": str(len(argv) - 1)})
        calls, self.calls = self.calls, self.calls + (argv[0],)
        try:
            self.run(func[0], inner, depth + 1)
        finally:
            self.calls = calls
        # Assignments inside a function are global unless declared local.
        local = set(re.findall(r"\b(?:local|declare|typeset)\s+(?:-\w+\s+)*([A-Za-z_]\w*)", func[0]))
        env.update({k: v for k, v in inner.items() if k not in local and re.fullmatch(r"[A-Za-z_]\w*", k)})

    def _pipeline(self, node: Node, env: dict, depth: int) -> None:
        parts = [c for c in node.named_children]
        start = len(self.out.commands)
        for p in parts:
            self._stmt(p, env, depth)
        cmds = self.out.commands[start:]
        if len(cmds) < 2:
            return
        last = cmds[-1]
        if last and _base(last[0]) in INTERPRETERS and not _has_script_arg(last):
            self.out.flags.add("pipe_to_shell")
            # echo <payload> | base64 -d | sh  -> decode and analyse the payload
            if any(c and c[0] in ("base64", "openssl", "xxd") for c in cmds[:-1]):
                payload = self._literal_feed(cmds)
                if payload is not None:
                    self.out.flags.add("decoded_payload")
                    self.run(payload, dict(env), depth + 1)
            elif cmds[0] and cmds[0][0] in ("echo", "printf") and len(cmds) == 2:
                self.run(" ".join(cmds[0][1:]), dict(env), depth + 1)
            if any(c and c[0] in ("curl", "wget", "fetch") for c in cmds[:-1]):
                self.out.flags.add("remote_code")

    def _literal_feed(self, cmds: list[list[str]]) -> str | None:
        first = cmds[0]
        if not first or first[0] not in ("echo", "printf"):
            return None
        data = " ".join(a for a in first[1:] if not a.startswith("-")).encode()
        for c in cmds[1:-1]:
            if not c:
                return None
            if c[0] == "base64" and any(a in ("-d", "-D", "--decode") for a in c[1:]):
                try:
                    data = base64.b64decode(data.strip() + b"===", validate=False)
                except (binascii.Error, ValueError):
                    return None
            elif c[0] == "xxd" and "-r" in c and "-p" in c:
                try:
                    data = binascii.unhexlify(re.sub(rb"\s", b"", data))
                except (binascii.Error, ValueError):
                    return None
            elif c[0] == "rev":
                data = data.strip()[::-1]
            elif c[0] == "tr":
                return None
            else:
                return None
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return None

    def _redirect(self, node: Node, env: dict, depth: int, body: Node | None) -> None:
        if node.type == "heredoc_redirect":
            text = "".join(self._txt(c) for c in node.named_children if c.type == "heredoc_body")
            # sh <<EOF ... EOF: the heredoc is the script
            if body is not None and body.type == "command":
                argv = self._argv(body, env, depth)
                if argv and _base(argv[0]) in SHELLS and not _has_script_arg(argv):
                    self.out.flags.add("heredoc_script")
                    self.run(text, dict(env), depth + 1)
            for c in node.named_children:
                if c.type == "file_redirect":
                    op = "".join(self._txt(x) for x in c.children if not x.is_named).strip(); to = [x for x in c.named_children if x.type != "file_descriptor"]
                    if to: self.out.tucked.append(Redirect((op, self._word(to[-1], env, depth))))
            return
        if node.type in ("file_redirect", "herestring_redirect"):
            op = ""
            target = None
            for ch in node.children:
                if not ch.is_named:
                    op += self._txt(ch)
                elif ch.type not in ("file_descriptor",):
                    target = ch
            if target is not None:
                self.out.redirects.append(Redirect((op.strip(), self._word(target, env, depth))))
                self._substitutions(target, env, depth)

    # ---- commands ----------------------------------------------------------------------------------
    def _command(self, node: Node, env: dict, depth: int) -> None:
        local_env = env
        for ch in node.named_children:
            if ch.type == "variable_assignment":  # FOO=bar cmd  (prefix assignment)
                name = ch.child_by_field_name("name")
                value = ch.child_by_field_name("value")
                if name is not None:
                    local_env = dict(local_env)
                    local_env[self._txt(name)] = self._word(value, env, depth) if value is not None else ""
        for ch in node.named_children:
            self._substitutions(ch, env, depth)
        argv = self._argv(node, local_env, depth)
        if not argv:
            return
        self._emit(argv, env, depth)

    def _argv(self, node: Node, env: dict, depth: int) -> list[str]:
        parts = [ch for ch in node.named_children
                 if ch.type not in ("variable_assignment", "file_redirect", "heredoc_redirect", "herestring_redirect")]
        # Pieces with no whitespace between them are one shell word. (tree-sitter splits `$IFS/` oddly.)
        groups: list[list[Node]] = []
        for ch in parts:
            if groups and ch.start_byte == groups[-1][-1].end_byte:
                groups[-1].append(ch)
            else:
                groups.append([ch])
        argv: list[str] = []
        for g in groups:
            if len(g) == 1 and not self._txt(g[0]).endswith("$"):
                w = self._word(g[0], env, depth)
                split = self._splittable(g[0])
            else:
                w = self._expand_text("".join(self._txt(n) for n in g), env)
                split = True
            if EACH in w:
                argv.extend(x for part in w.split(EACH) for x in (part.split() if split else [part]))
            elif split and re.search(r"\s", w):
                argv.extend(w.split())  # unquoted expansion: the shell splits it into words
            elif w != "" or not split:
                argv.append(w)
        return argv

    def _splittable(self, node: Node) -> bool:
        if node.type in ("simple_expansion", "expansion", "command_substitution"):
            return True
        if node.type in ("command_name", "concatenation"):
            return any(self._splittable(c) for c in node.named_children)
        return False

    def _expand_text(self, raw: str, env: dict) -> str:
        """Expand $VAR / ${VAR} in raw unquoted text and drop quote characters, as the shell would."""
        def sub(m):
            name = m.group(1) or m.group(2)
            if name == "IFS":
                self.out.flags.add("obfuscated")
                return " "
            if name in env:
                return env[name]
            self.out.flags.add("unresolved_variable")
            return m.group(0)
        s = re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)", sub, raw)
        if "'" in s or '"' in s:
            self.out.flags.add("obfuscated")
            s = s.replace("'", "").replace('"', "")
        return self._unescape(s)

    def _emit(self, argv: list[str], env: dict, depth: int) -> None:
        argv = list(argv)
        # strip wrappers: sudo -u x rm ..., env A=b rm ..., timeout 5 rm ...
        guard = 0
        while argv and _base(argv[0]) in WRAPPERS and guard < 6:
            guard += 1
            w = _base(argv[0])
            if w in ("sudo", "doas", "su"):
                self.out.flags.add("privileged")
            rest = argv[1:]
            if w == "su":
                if "-c" in rest:
                    i = rest.index("-c")
                    if i + 1 < len(rest):
                        self.out.commands.append(["su"])
                        self.run(rest[i + 1], dict(env), depth + 1)
                return
            while rest and (rest[0].startswith("-") or (w == "env" and "=" in rest[0]) or
                            (w in ("timeout", "nice") and re.fullmatch(r"[0-9.]+[smhd]?", rest[0]))):
                if w == "sudo" and rest[0] in ("-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-U") and len(rest) > 1:
                    rest = rest[2:]
                else:
                    rest = rest[1:]
            if not rest:
                self.out.commands.append([w])
                return
            argv = rest
        if not argv:
            return
        if argv[0] in self.funcs and argv[0] not in self.calls:
            self._call(argv, env, depth)
            return
        if argv[0].startswith("\\"):
            argv[0] = argv[0].lstrip("\\")
        if "/" in argv[0] and not argv[0].startswith("./"):
            self.out.flags.add("absolute_binary")
        full, argv = argv[0], Cmd(argv)
        argv[0], argv.path = _base(full), full
        name = argv[0]
        self.out.commands.append(argv)
        if self.follow:
            argv.cwd = env.get("PWD")
            if name in ("cd", "pushd", "popd"):
                to = [x for x in argv[1:] if x != "--"]
                new = join(env.get("PWD"), to[0]) if len(to) == 1 and to[0] != "-" else "~" if not to and name == "cd" else None
                if new and "$" not in new:
                    env["PWD"] = new
                else:
                    env.pop("PWD", None)
        # things that execute other text
        if name == "eval":
            self.out.flags.add("eval")
            self.run(" ".join(argv[1:]), dict(env), depth + 1)
        elif name in SHELLS or name in ("python", "python3", "perl", "ruby", "node"):
            if "-c" in argv[1:] or "-e" in argv[1:]:
                key = "-c" if "-c" in argv[1:] else "-e"
                i = argv.index(key, 1)
                if i + 1 < len(argv):
                    if name in SHELLS:
                        self.out.flags.add("nested_shell")
                        self.run(argv[i + 1], dict(env), depth + 1)
                    else:
                        self.out.flags.add("inline_script")
        elif name == "xargs":
            self.out.flags.add("xargs")
            i = 1
            while i < len(argv) and argv[i].startswith("-"):
                i += 2 if argv[i] in ("-I", "-n", "-P", "-L", "-d", "-E", "-s") else 1
            if i < len(argv):
                self._emit(argv[i:], env, depth)
        elif name == "find":
            if "-delete" in argv:
                self.out.flags.add("find_delete")
            for key in ("-exec", "-execdir", "-ok", "-okdir"):
                idx = [i for i, a in enumerate(argv) if a == key]
                for i in idx:
                    end = next((j for j in range(i + 1, len(argv)) if argv[j] in (";", "+", "\\;")), len(argv))
                    if end > i + 1:
                        self._emit([a for a in argv[i + 1:end] if a != "{}"], env, depth)
        elif name == "alias":
            for a in argv[1:]:
                if "=" in a:
                    k, v = a.split("=", 1)
                    env["__alias_" + k] = v
            self.out.flags.add("alias")
        elif "__alias_" + name in env:
            self.out.flags.add("alias")
            self.out.commands.pop()
            self.run(env["__alias_" + name] + " " + " ".join(argv[1:]), dict(env), depth + 1)

    # ---- words -------------------------------------------------------------------------------------
    def _substitutions(self, node: Node, env: dict, depth: int) -> None:
        """Analyse every $(...) / `...` / <(...) inside a word as commands in their own right."""
        stack = [node]
        while stack:
            n = stack.pop()
            if n.type in ("command_substitution", "process_substitution"):
                self.out.flags.add("command_substitution")
                for ch in n.named_children:
                    self._stmt(ch, dict(env), depth + 1)
                continue
            stack.extend(n.named_children)

    def _word(self, node: Node | None, env: dict, depth: int) -> str:
        if node is None:
            return ""
        t = node.type
        if t == "array" and self.follow:
            return EACH.join(self._word(c, env, depth) for c in node.named_children)
        if t == "command_name":
            return "".join(self._word(c, env, depth) for c in node.named_children) or self._unescape(self._txt(node))
        if t in ("word", "number"):
            return self._unescape(self._txt(node))
        if t == "raw_string":
            self._note_split(node)
            return self._txt(node)[1:-1]
        if t == "ansi_c_string":
            self.out.flags.add("obfuscated")
            body = self._txt(node)[2:-1]
            try:
                return codecs.decode(body.encode("latin-1", "backslashreplace"), "unicode_escape")
            except (UnicodeDecodeError, ValueError):
                return body
        if t == "string":
            self._note_split(node)
            parts = []
            for c in node.named_children:
                if c.type == "string_content":
                    parts.append(self._txt(c).replace('\\"', '"').replace("\\$", "$").replace("\\\\", "\\"))
                else:
                    parts.append(self._word(c, env, depth))
            if not node.named_children:
                return self._txt(node)[1:-1]
            return "".join(parts)
        if t == "concatenation":
            if len(node.named_children) > 1:
                self.out.flags.add("concatenated_word")
            return "".join(self._word(c, env, depth) for c in node.named_children)
        if t in ("simple_expansion", "expansion"):
            return self._expand(node, env)
        if t == "command_substitution":
            inner = Canon()
            w = _Walker(inner, {k: list(v) for k, v in self.funcs.items()}, self.calls, self.follow)
            src = self._txt(node)
            body = src[2:-1] if src.startswith("$(") else src[1:-1]
            w.run(body, dict(env), depth + 1)
            # $(echo rm) / `printf rm` -> "rm"
            if len(inner.commands) == 1 and inner.commands[0] and inner.commands[0][0] in ("echo", "printf"):
                self.out.flags.add("obfuscated")
                return " ".join(a for a in inner.commands[0][1:] if not a.startswith("-"))
            path = _path_of(inner.commands[0], env.get("PWD")) if self.follow and len(inner.commands) == 1 and inner.commands[0] else None
            return path or "$(" + inner.text + ")"
        if t == "string_content":
            return self._txt(node)
        if t == "arithmetic_expansion":
            return self._txt(node)
        return self._txt(node)

    def _expand(self, node: Node, env: dict) -> str:
        raw = self._txt(node)
        m = re.fullmatch(r"\$\{?#?([A-Za-z_][A-Za-z0-9_]*|[0-9@*#?$!-])(.*?)\}?", raw)
        name = m.group(1) if m else raw.strip("${}")
        rest = m.group(2) if m else ""
        if name == "IFS":
            self.out.flags.add("obfuscated")
            return " "
        if self.follow and name in env:
            val = env[name]
            if (rest or "").startswith(":?"): return val.replace(TEMP, SURE)
            if rest in ("%/*", "%%/*"): return val.rsplit("/", 1)[0] if "/" in val else val
            if rest == "##*/": return val.rsplit("/", 1)[-1]
            if rest not in ("[@]", "[*]"): val = val.split(EACH)[0]
            elif raw.startswith("${#"): return "$" + name
            else: return val
        if name in env:
            val = env[name]
            sub = re.fullmatch(r":(\d+)(?::(\d+))?", rest or "")
            if sub:  # ${a:0:2}
                self.out.flags.add("obfuscated")
                s = int(sub.group(1))
                return val[s:s + int(sub.group(2))] if sub.group(2) else val[s:]
            return val
        if name in ("HOME",):
            return "~"
        default = re.fullmatch(r":?[-=](.+)", rest or "")
        if default and name not in env:  # ${1:-/srv/data}
            d = default.group(1).strip("\"'")
            if self.follow: d = re.sub(r"\$\{?([A-Za-z_]\w*)\}?", lambda m: env.get(m[1], "~" if m[1] == "HOME" else m[0]), d)
            return d
        self.out.flags.add("unresolved_variable")
        return "$" + name

    def _note_split(self, node: Node) -> None:
        # 'r''m' or "r"m: quotes inside what would otherwise be a plain word
        parent = node.parent
        if parent is not None and parent.type in ("concatenation", "command_name"):
            if parent.type == "concatenation" or len(self._txt(node)) <= 4:
                self.out.flags.add("obfuscated")

    def _txt(self, node: Node) -> str:
        return self.src[node.start_byte:node.end_byte].decode("utf-8", "replace")

    @staticmethod
    def _unescape(s: str) -> str:
        return re.sub(r"\\(.)", r"\1", s)


TEMP = "veto-mktemp"  # stands for the random name mktemp picks
SURE = "veto-mktemq"  # the same, where the command stops if mktemp failed
EACH = "\x1f"  # between the items of a shell array


def join(cwd: str | None, path: str) -> str:
    return path if path.startswith(("/", "~", "$")) or not cwd else posixpath.normpath(cwd + "/" + path)


def _path_of(cmd: list, cwd: str | None) -> str | None:
    """The path $(pwd), $(mktemp -d), $(realpath x), $(dirname x) or $(basename x) prints, when the text settles it."""
    n, args = cmd[0], list(cmd[1:])
    if n == "pwd":
        return cwd
    if n == "mktemp":
        folder, base, names = False, None, []
        while args:
            x = args.pop(0)
            if x in ("-d", "--directory"): folder = True
            elif x in ("-p", "-t") or re.fullmatch(r"-[dqu]*p", x):
                folder |= "d" in x
                if x != "-t": base = args.pop(0) if args else None
                elif args and not args[0].startswith("-"): args.pop(0)
                if x == "-t": base = base or "/tmp"
            elif x.startswith("--tmpdir"): base = x[9:] or "/tmp"
            elif x.startswith("-"): folder |= "d" in x and not x.startswith("--")
            else: names.append(x)
        if not folder or len(names) > 1 or any("$" in x for x in names + [base or ""]): return None
        name = re.sub(r"X{3,}", TEMP, names[0]) if names else TEMP
        return None if TEMP not in name.rsplit("/", 1)[-1] else name if name.startswith("/") else f"{base or ('/tmp' if not names else '.')}/{name}"
    paths = [x for x in args if not x.startswith("-")]
    if len(paths) != 1 or "$" in paths[0]: return None
    if n in ("realpath", "greadlink") or n == "readlink" and len(args) > 1: return join(cwd, paths[0]) if cwd or paths[0].startswith(("/", "~")) else None
    if n == "dirname": return posixpath.dirname(paths[0].rstrip("/")) or "."
    if n == "basename": return posixpath.basename(paths[0].rstrip("/"))
    return None


def _base(name: str) -> str:
    return os.path.basename(name) if "/" in name else name


def _has_script_arg(argv: list[str]) -> bool:
    """`bash script.sh` runs a file, `bash` / `bash -s` / `bash -` reads stdin."""
    for a in argv[1:]:
        if a in ("-", "-s"):
            return False
        if not a.startswith("-"):
            return True
    return False


def flatten(source: str, max_chars: int = 1500) -> str:
    """The script as plain commands, one per line: names filled in, functions and loops unrolled, repeats dropped."""
    c = canonicalize(source)
    lines = [re.sub(r"\$\([^$]{60,}\)+", "$(...)", " ".join(a)) for a in c.commands if a]
    lines += [f"{op} {t}" for op, t in c.redirects if ">" in op and t not in ("/dev/null", "1", "2", "&1", "&2")]
    return "\n".join(dict.fromkeys(x for x in lines if x.strip()))[:max_chars]
