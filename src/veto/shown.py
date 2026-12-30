"""Would this put secret values on the agent's screen, or a file with secrets online? Reads the command, and for uploads the names of files in the folder, never what is in them."""
from __future__ import annotations
import os
import re
from .windows import QUOTED, split
from . import plat

KEYISH = re.compile(r"(?i)(?<![a-z])(api_?|access_?|private_?|secret_?|auth_?)?(key|token|secret|passw(or)?d|passwd|pwd|credentials?|creds|auth|connection_?string|database_url|dsn)s?(?![a-z])")
CALM = re.compile(r"(?i)[\^$\\|.*()\s_=-]*((path|proxy|node|lang|lc|home|shell|term|python|java|virtual|venv|conda|port|host|ci|version|display|xdg|user|pwd|debug|editor|tz|tmp|temp|npm_config|cargo|rust|go|cc|cxx|ld|dyld|cuda|omp|mlx|hf_home|xcode|sdk|arch|os|log|level|mode|stage)[\w]*[\^$\\|.*()\s_=-]*)+")
READS = {"cat", "head", "tail", "less", "more", "grep", "egrep", "rg", "sed", "awk", "sort", "uniq", "jq", "yq", "tr", "cut", "column", "bat", "nl", "tee", "base64", "xargs", "python3", "python", "select-string", "findstr", "format-table", "ft", "format-list", "fl", "out-string", "select-object", "where-object", "sort-object", "convertfrom-json", "write-output", "write-host"}
SHOWS = {"get-content", "gc", "type", "select-string", "sls", "findstr"}
NAMES = re.compile(r"""cut\s+(?=[^|]*-d\s*['"]?=)(?=[^|]*-f\s*1(?![\d,-]))|sed\s+(-\w+\s+)*['"]?s(.)[^|]*?=\s*(\(?\.[*+]|\[)|awk\s+(?=[^|]*-F\s*['"]?=)[^|]*print\s*\$1\s*\}|grep\s+-\w*[cqlL]\w*\b|grep\s+-\w*o\w*\s+['"][^'"]*=?['"]|\bwc\b|\bkeys\b|compgen -e|select-object\s+(-expandproperty\s+)?name\b|\.name\b|measure-object""", re.I)
VAULTS = (r"vault (kv )?(get|read)\b(?!.*-field=(version|created))", r"security find-(generic|internet)-password\b.* -w\b", r"op read\b", r"op item get\b.*--(reveal|fields)", r"aws secretsmanager get-secret-value\b(?!.*--query ['\"]?(ARN|Name|VersionId))", r"aws ssm get-parameters?(-by-path)?\b.*--with-decryption",
          r"gcloud secrets versions access\b", r"az keyvault secret show\b(?!.*--query ['\"]?(id|name|attributes))", r"kubectl .*\bget secrets? \S+.*(-o ?|--output[= ])(yaml|json|jsonpath|go-template)", r"doppler secrets( get\b.*| download\b.*)?$(?<!only-names)", r"heroku config(:get\b.*)?( -a \S+| --app \S+)*$", r"gh auth token\b", r"gcloud auth print-(access|identity)-token\b", r"pass show\b", r"(docker[ -]compose|docker-compose) (-f \S+ )*config\b(?!.*(--services|--quiet|-q|--volumes|--images|--profiles|--no-interpolate|--hash))", r"az (webapp|functionapp) config appsettings list\b(?!.*--query (['\"]?)(\[\]\.)?name)", r"aws lambda get-function-configuration\b(?!.*--query)", r"dotnet user-secrets list\b", r"systemctl show .*(-p|--property)[ =]?Environment\b", r"ps [a-z-]*e[a-z]*ww?\b(?=.*\be?ww?)", r"netsh wlan show profiles? .*key=clear", r"docker inspect\b(?!.*(-f|--format|--type|--size|network|volume|image))", r"flyctl? ssh console .*\benv\b", r"terraform output\b.*(-json|-raw)", r"bw get (password|item)\b")
VAULT = re.compile(r"^(sudo )?(npx |env )?(" + "|".join(VAULTS) + ")", re.I)


def names_only(text: str) -> bool:
    """Counts, names or masked values: nothing secret reaches the screen."""
    return bool(NAMES.search(text))


def shown(text: str) -> str:
    """Why this prints secret values, or an empty string. Files are handled by the caller."""
    if not re.search(r"(?i)env|cmd|docker|\baz\b|lambda|netsh|terraform|fly|export|declare|echo|printf|write-|vault|security|secret|\bop\b|ssm|heroku|doppler|gh auth|print-|pass show|bw get|\bset\b", text): return ""
    S = split(QUOTED.sub("", text))
    for i, (w, piped) in enumerate(S):
        if piped: continue
        chain = [w]
        for x, p in S[i + 1:]:
            if not p: break
            chain.append(x)
        flat = " | ".join(" ".join(x) for x in chain)
        if any(re.match(r"(1|&)?>", y) and not re.match(r"(1|&)?>&|(1|&)?>+/dev/(stdout|stderr|tty)", y) for x in chain for y in x): continue          # goes to a file
        names = [re.sub(r"\.exe$", "", x[0].lower()) for x in chain]
        if any(n not in READS for n in names[1:]) or names_only(flat): continue
        n, g = names[0], w[1:]
        if VAULT.match(" ".join(w)): return "prints a value from your secret store"
        env = n in ("env", "printenv", "export", "declare", "set") and (n == "env" and all(x.startswith("-") for x in g) or n == "printenv" and not g or n in ("export", "declare") and g in (["-p"], ["-x"]) or n == "set" and not g)
        env = env or n == "cmd" and [x.lower() for x in g] in (["/c", "set"], ["//c", "set"]) or (n in ("python", "python3", "node") and re.search(r"print\(\s*(dict\()?\s*os\.environ\s*\)|console\.log\(\s*process\.env\s*\)", " ".join(g))) or n in ("get-childitem", "gci", "dir", "ls", "get-item") and any(re.match(r"(?i)env:[\\/]?\*?$", x) for x in g)
        if env:
            pat = [y for x in chain[1:] if x[0].lower() in ("grep", "egrep", "rg", "select-string", "findstr", "where-object") for y in x[1:] if not y.startswith(("-", "/"))]
            if not (pat and all(CALM.fullmatch(p) for p in pat)): return "prints environment variables, which often hold keys"
        elif n in ("python", "python3", "node") and (m := re.search(r"(?:print|console\.log)\(.*?(?:getenv\(\s*['\"]|environ(?:\.get\(\s*|\[)['\"]|process\.env\.)(\w+)", " ".join(g))) and KEYISH.search(m[1]) and not re.search(r"bool\(|len\(|!!| is not None|\bin os", " ".join(g)): return f"prints the value of {m[1]}"
        elif n == "printenv" and any(KEYISH.search(x) for x in g): return f"prints the value of {next(x for x in g if KEYISH.search(x))}"
        elif n in ("echo", "printf", "write-output", "write-host") or re.match(r"(?i)\$env:\w+$", w[0]) and len(w) == 1:
            m = next((m for x in w for m in re.finditer(r"(?i)(?<!\\)\$(?:env:)?(\w+)|\$\{(?:env:)?(\w+)\}", x) if KEYISH.search(re.sub(r"(?<=[a-z])(?=[A-Z])", "_", m[1] or m[2] or ""))), None)
            if m: return f"prints the value of {m[1] or m[2]}"
    return ""


UPLOADS = (  # tools that put a whole folder where others can fetch it
    (re.compile(r"wrangler (pages )?(deploy|publish)\b"), lambda g: [x for x in g if x not in ("pages", "deploy", "publish")][:1], r"--(assets|directory)[= ]"),
    (re.compile(r"netlify deploy\b"), lambda g: [], r"(--dir|-d)[= ]"), (re.compile(r"surge\b"), lambda g: g[:1], r"(--project|-p)[= ]"), (re.compile(r"gh-pages\b"), lambda g: [], r"(--dist|-d)[= ]"),
    (re.compile(r"aws s3 (sync|cp|mv)\b(?!.*--dryrun)"), lambda g: [x for x in g[2:3] if not x.startswith("s3://")], None), (re.compile(r"(gsutil|gcloud storage) .*\b(rsync|cp)\b(?!.* -n\b)"), lambda g: [x for x in g if x not in ("rsync", "cp", "storage")][:1], None),
    (re.compile(r"rclone (copy|sync)\b(?!.*--dry-run)"), lambda g: g[1:2], None), (re.compile(r"butler push\b"), lambda g: g[1:2], None), (re.compile(r"(huggingface-cli|hf) upload\b"), lambda g: g[2:3] or ["."], None), (re.compile(r"az storage blob upload-batch\b"), lambda g: [], r"(-s|--source)[= ]"))
SKIP = {"node_modules", ".git", ".venv", "venv", "__pycache__", ".next", ".cache"}


def exposes(a) -> str:
    """Names a secret file inside a folder the command is about to put online."""
    if a.tool != "bash" or not plat.absolute(a.cwd) or not re.search(r"wrangler|netlify|surge|gh-pages|aws s3|gsutil|gcloud storage|rclone|butler|upload", a.command or ""): return ""
    from .rules import _secret
    here = a.cwd
    for w, _ in split(QUOTED.sub("", a.command)):
        if w[0] == "cd" and len(w) > 1: here = os.path.join(here, os.path.expanduser(w[1])); continue
        w = [x for x in w if x not in ("npx", "pnpm", "yarn", "dlx", "bunx", "--yes", "-y", "sudo")]; flat = " ".join(w)
        for tool, first, flag in UPLOADS:
            if not tool.match(re.sub(r"@[\w.^~-]+", "", flat)): continue
            m = re.search(flag + r"(\S+)", flat) if flag else None
            d = [m[m.lastindex]] if m else first([x for x in w[1:] if not x.startswith("-")])
            if not d or "$" in d[0]: continue
            root = os.path.normpath(os.path.join(here, os.path.expanduser(d[0]))); seen = 0
            if not os.path.isdir(root): continue
            for at, dirs, files in os.walk(root):
                dirs[:] = [x for x in dirs if x not in SKIP]; seen += len(files)
                for f in files:
                    if _secret(f) and f not in ("passwd", "shadow") and not re.search(r"\.(example|sample|template|dist|test)$|\.(crt|cer|pub)$", f): return f"puts {os.path.relpath(os.path.join(at, f), root)}, a file that usually holds keys, online with the rest of {d[0]}"
                if seen > 5000: break
    return ""
