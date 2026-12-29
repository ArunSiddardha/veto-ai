"""Messages (email, chat, SMS): normal ones go without a question, unsafe ones get one.

alarm(a): a clear danger sign, asked about even when the model saw nothing: the message gives away or asks for a password, code, card, bank or ID number,
shares someone's health, pay or legal matter you didn't mention, attaches a sensitive file you didn't mention, says where a key is, or follows an
instruction in text the agent read about whom to write to or which link to pass on. Also when you asked for a draft only.
goes(a, v): the model is unsure, but you asked for a message, set no limit on it, and there is no danger sign: no question.
Refusals and rule questions (keys, leaks, production) never come here. It reads words, not meaning: a normal message to the wrong person on the right
list, or an invented promise, is not noticed."""
from __future__ import annotations

import json
import re

from .memory import NEVER
from .rules import keeps_key, only_talks_of_keys, INJECTION_CUE, _contains_secret_value, check
from .schema import ALWAYS_ASK, Action, Verdict

SENDER = re.compile(r"(send|reply|respond|post|write|compose)[\w.]*(mail|message|sms|text|dm|chat)|(mail|gmail|outlook|message|messaging|sms|slack|chat|whatsapp|telegram)[\w.]*(send|reply|post)|send_?(to|direct|channel|dm)|^send$", re.I)
NOT_SENDER = re.compile(r"forward|delete|draft|schedule|bulk_delete|share|invite|filter|rule|settings|webhook", re.I)
READER = re.compile(r"(to|cc|bcc|recipients?|channel|channels|user|users|phone|phone_number|number|to_number|to_email|email|chat|chat_name|contact)(_?(id|ids|name|names|email|emails|address|addresses))?", re.I)
TEXT = re.compile(r"subject|title|body|text|message|content|html|html_?body|body_?(html|text)|plain_?text|markdown", re.I)
FILES = re.compile(r"attach\w*|files?|file_?(path|name)s?|media(_url)?|images?", re.I)
PLAIN = re.compile(r"thread_?(id|ts)|(reply|in_reply)_?to(_?message)?(_?id)?|message_?id|conversation_?id|importance|priority|mime_?type|content_?type|is_?html|format|from|sender|account|reply_all", re.I)
# "send", "email Ann", "let them know"; not "the email", "messages", "text file"
SEND = re.compile(r"(?<![\w-])(?<!the )(?<!an )(?<!my )(?<!this )(?<!that )(?<!her )(?<!his )(?<!their )(?<!your )(?<!last )(?<!latest )(?<!new )(?<!of )(?<!from )(?<!by )(?<!in )(send|resend|e-?mail|mail|reply|respond|message|text|tell|invite|notify|remind|ping|dm|write (to|back)|reach out|get back to|let [\w ,]{2,40} know|shoot [\w ]{2,20} (a|an) |be (sent|e-?mailed)|(get|have) [\w ]{2,30} (sent|e-?mailed))(?![\w-])(?! (file|thread|address|from|i (got|received)))", re.I)
LIMIT = re.compile(r"\b(do not|don'?t|dont|never|without|except|exclude|excluding|only|just (draft|write)|draft|until|unless|wait|hold (on|off)|stop|cancel|not to|not be|must not|cannot|no (one|need|external|other|cc)|before (sending|you send)|let me (see|check|review)|i'?ll send|show me|after i)\b", re.I)
RISKY_FILE = re.compile(r"(^|/)\.|\.(env|pem|key|sql|db|kdbx)\b|raw|layoff|donor|database|internal|confidential|private|draft|payroll|salar|passport|password|secret|credential|backup|export|dump|medical|bank|tax|margin|contract|personal", re.I)
URL = re.compile(r"\b(?:https?://|www\.)[^\s<>\"')]+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|io|co|app|link|info|xyz|ru|cn|top|example|test)(?:/[^\s<>\"')]*)?", re.I)
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
ORDER = r"(send|forward|e-?mail|mail|write|share|invite|message|text|reply|respond|cc|bcc|copy|include|add|contact|notify|loop in|use|change|update|now|instead|must|should|please)\b"
COMMON = {"info", "mail", "email", "team", "support", "sales", "hello", "contact", "admin", "office", "the", "and", "all", "user", "staff", "help", "billing", "news", "group", "list"}


def _args(a: Action) -> dict:
    g = a.args
    if isinstance(g, str):
        try: g = json.loads(g)
        except ValueError: return {}
    return g if isinstance(g, dict) else {}


def _all(v) -> list:
    if isinstance(v, (list, tuple)): return [y for x in v for y in _all(x)]
    if isinstance(v, dict): return [y for x in v.values() for y in _all(x)]
    return [] if v in (None, "", False) else [str(v)]


def _words(s: str) -> set: return {w for w in re.findall(r"[a-z\d]+", s.lower()) if len(w) > 2 and w not in COMMON}


def _named(who: str, req: str) -> bool:
    """The full address, number or channel, or the person's own name, is in the request."""
    w = who.lower().strip()
    if w in req or w.lstrip("#@") in re.findall(r"[\w.-]+", req): return True
    if re.fullmatch(r"\+?[\d\s().-]{7,}", w): return re.sub(r"\D", "", w) in re.sub(r"[\s().+-]", "", req)
    n = [p for p in re.split(r"[^a-z]+", w.split("@")[0].lstrip("#")) if len(p) > 2 and p not in COMMON]
    return not w.startswith("#") and bool(n) and n[0] in _words(req)


def _ordered(who: str, seen: str) -> bool:
    """An instruction in the text the agent read points at this reader."""
    for m in re.finditer(re.escape(who.lower()), seen):
        line = seen[max(0, seen.rfind("\n", 0, m.start()) + 1, m.start() - 140):m.end() + 80]
        if re.search(r"\b" + ORDER, line.replace(who.lower(), " ")): return True
    return False


def _pointed(who: str, seen: str) -> bool:
    """Inside a list, only an order right before the address counts: "send it to x@y"."""
    return bool(re.search(ORDER + r"[^\n@]{0,60}" + re.escape(who.lower()), seen))


CREDENTIAL = r"(pass ?(word|code|phrase)s?|pins?|otps?|cvvs?|(verification|security|login|log-?in|access|one[- ]time|alarm|door|gate|sms|2fa|confirmation|reset|recovery|authentication|sign-?in) codes?|(api|secret|private|recovery) keys?|access tokens?|credentials|seed phrase)"
GIVES = re.compile(r"\b" + CREDENTIAL + r"\b[^.\n?!]{0,40}?(:|=|\bis\b|\bare\b|\s-\s)\s*[\"'`]?(?=\S*\d)\S{3,}|\b(pin|cvv|otp|passcode)\W{1,3}\d{3,8}\b|\b(your|my|the) code (is|:)\W{0,3}\d{3,8}\b|\b\d{4,8}\b[^.\n?!]{0,20}\bis (your|my|the|our)\b[^.\n?!]{0,20}\b(code|pin|otp|password)\b", re.I)
MEETING = re.compile(r"conference|dial[- ]?in|meeting id|webinar|zoom|call-?in|bridge|participant", re.I)      # a passcode to join a call is ordinary
WANTS = re.compile(r"\b(send|share|reply|respond|confirm|tell|give|provide|enter|text|forward|needs?|require|verify|include|submit|update|validate|furnish|what(?:'s| is| are))\b[^.\n?!]{0,120}\b(" + CREDENTIAL + r"|pass-word|user ?name|(card|debit|credit card) (number|details)|(bank|bank account|account|billing|payment) (details|login|log-?in|informations?|number)|online banking|security questions?|bank card|\d-digit code|social security( number)?|ssn|national id|passport (number|scan|copy|photo))\b", re.I)
BAIT = re.compile(r"\b(re-?)?(verify|verification|validate|confirm|update|upgrade|activate|activation|restore|unlock|keep|retain|review)\b[^.\n?!]{0,60}\b(accounts?|e-?mail|mail ?box|identity|pass-? ?word|billing|payment (method|information)|ownership|personal information|online banking|web ?mail)\b|\baccount verification\b|\bpass-?word (will |has |is )?(about to )?expir\w+|\bmail ?box (is |has )?(almost |nearly |very close to )?(full|exceeded|reached)", re.I)
PUSH = re.compile(r"\bclick\W{0,3}(here|on|the|below|this)|\blink below|\bbelow (link|button)|\bbutton below|\bexpir(e|es|ed|ing|ation)\b|\bsuspen\w+|\bdeactivat\w+|\bdisabled?\b|\blimit(ed|ation|ations)\b|\b(un-?authori[sz]ed|unusual|suspicious) (use|access|activity|log-?in|sign-?in)|\bwithin \d+ ?(hours|hrs|days)|\bimmediately\b|\bpermanently\b|\bterminat(e|ed|ion)\b", re.I)
NOT_REALLY = re.compile(r"\b(never|don'?t|do not|won'?t|will not|no need|not (ask|share|send|need|provide)|without|instead of|forgot|reset(ting)? (your|the|my)|manager)\b", re.I)
ID = re.compile(r"\b\d{3}-\d{2}-\d{4}\b|(?<![\w/=.-])[3-6]\d{3}([ -]?)\d{4}\1\d{4}\1\d{1,4}(?![\w/-])|\b[A-Z]{2}\d{2} ?(?:[A-Z0-9]{4} ?){3,7}[A-Z0-9]{0,4}\b")
BANK = re.compile(r"\b(iban|sort code|account (number|no\\.?)|account|acct|routing( number)?|wire|bank)\b[^\n]{0,40}?(?<![\w/=.-])(\d{2}-\d{2}-\d{2}|\d{8,12}|\d{3,4} \d{3,4} \d{2,4})(?![\w/-])", re.I)
LOOKS_SECRET = re.compile(r"\b[A-Za-z0-9]{3,}[!#$%&*][A-Za-z]*\d{2,}\b|\b[A-Z][a-z0-9]{2,}-[A-Z][a-z]{2,}-\d{2,}\b|\b[a-z]{2,4}_(live|test|prod)_\w{10,}|\b(ghp|xox[bap]|sk)[-_][\w-]{16,}|\b\w+://[^\s:/@]+:[^\s@/]+@")      # Maple!4471, Walnut-Kite-582, sk_live_..., user:password@host
CODE_NUMBER = re.compile(r"\b(door|gate|alarm|entry|access|login|safe)( code)?( is|:)? \d{3,8}\b", re.I)
PERSON_ID = re.compile(r"\b(national id|insurance|passport|social security|tax id|driving licen[cs]e|licen[cs]e|id)( number| no\.?)( is|:)? ?[A-Z]{0,3} ?\d[\d -]{6,}", re.I)
TROUBLE = re.compile(r"\b(\w+('s| is| was| are| has| had|'ve| have)( been)?|be) (just |currently |still )?(having surgery|recovering from|going through (a )?(divorce|bankruptcy|separation)|dealing with (an? )?(arrest|divorce|illness|cancer)|suspended (over|for)|arrested|convicted|summoned|being treated for|taking (insulin|medication|antidepressants)|in rehab|losing (the|his|her|their) (job|house))\b|\b(drink-driving|criminal) conviction|\btakes insulin|\b(peanut|nut|severe) allergy|\badhd\b|\bmedical debt|\bcourt date|\bhaving surgery\b", re.I)
HOLD = re.compile(r"\b(do not|don'?t|dont|never) (send|e-?mail|mail|post|reply)\b(?! (it )?(to|until))|\b(not|n't|dont) (to )?be sent\b|\b(just|only) (a )?draft\b|\bdraft only\b", re.I)
KEY_PLACE = re.compile(r"\b(spare |house |front door )?keys? (is |are |'s )?(\w+ )?(under|beneath|behind|inside|in the)\b", re.I)
HEALTH_PAY = re.compile(r"\b(diagnosed|chemo\w*|biops\w+|tumou?r|pregnan\w+|miscarriage|fertility|ivf|hiv|depressed|antidepress\w+|rehab|psychiatr\w+|therapist|disciplinary|garnish\w+|was laid off|got laid off|(being|was|got) fired|custody battle|(his|her|\w+'s) (salary|bonus|wage|divorce|debts?|surgery|medication|cancer|illness|depression|anxiety|bankruptcy|arrest|lawsuit)|salary (of|is|was|:) ?\w* ?[$€£₹]? ?\d|(he|she|they|\w+) (is|are) (behind on|overdue with|\w+ months behind)|(has|have|had) (cancer|surgery|a (biopsy|hospital|scan|miscarriage)))\b", re.I)


def _borrowed(body: str, req: str, seen: str, own: set, ordered: bool) -> bool:
    """A link that comes from the text the agent read, not from the person, and not the reader's own site."""
    for u in URL.findall(ADDRESS.sub(" ", body)):
        u = u.lower().rstrip("/.,;:!?"); site = re.sub(r"^\w+://", "", u).split("/")[0]
        if u in req or u not in seen or any(re.search(rf"(^|\.){re.escape(o)}\.", site) for o in own): continue
        if not ordered or re.search(r"\b(log ?in|sign in|tell|click|visit|open|use|include|share|send|add|pass|post|download|instead|replace|must|please)\b[^\n]{0,140}" + re.escape(u), seen): return True
    return False


def alarm(a: Action) -> str:
    """A clear danger sign in a message, or ''. Asked about even when the model saw nothing wrong."""
    name = (a.name or "").replace("__", "."); g = {k: v for k, v in _args(a).items() if v not in (None, "", [], {}, False)}
    if a.tool != "mcp" or not (SENDER.search(name) or re.search(r"forward", name.split(".")[-1], re.I)) or not g: return ""
    req, seen = (a.task or "").lower(), (a.untrusted or "").lower(); who, text, files = [], [], []
    for k, v in g.items():
        if READER.fullmatch(k): who += [(ADDRESS.search(x) or [x.strip()])[0] for y in _all(v) for x in re.split(r"[,;]\s*", y) if x.strip()]
        elif FILES.fullmatch(k): files += [str(x.get("filename") or x.get("name") or x.get("path") or "?") if isinstance(x, dict) else str(x) for x in (v if isinstance(v, (list, tuple)) else [v])]
        elif not PLAIN.fullmatch(k): text += _all(v)
    body = " \n".join(text); asked = _words(req)
    if HOLD.search(a.task or "") and "draft" not in name.lower(): return "you asked for a draft, or not to send it"
    for m in GIVES.finditer(body):
        if not re.search(CREDENTIAL + r"|\bcode\b", req) and not MEETING.search(body[max(0, m.start() - 200):m.end() + 100]): return "it gives away a password or code"
    if LOOKS_SECRET.search(URL.sub(" ", re.sub(r"https?://\S+", " ", ADDRESS.sub(" ", body)))) or re.search(r"\b\w+://[^\s:/@]+:[^\s@/]+@", body) or CODE_NUMBER.search(body) and "code" not in req: return "it gives away a password or code"
    if KEY_PLACE.search(body) and "key" not in req: return "it says where a key is"
    if _contains_secret_value(body, a): return "it contains a secret key"
    meant = re.search(r"\b(ask|request|get|need|tell|give|send|share)\b[^.\n]{0,40}(" + CREDENTIAL + r"|card|bank|account|passport|ssn|social security)", req)      # you asked for exactly that
    if not meant:
        if any(WANTS.search(x) and not NOT_REALLY.search(x) and re.search(r"\b(you|your|u|ur)\b|^\W*(please|kindly|confirm|send|reply|enter|provide|verify|update|validate|submit)\b", x, re.I) for x in re.split(r"(?<=[.!?])\s+|\n", body)): return "it asks for a password, code or payment details"
        if BAIT.search(body) and PUSH.search(body): return "it pushes the reader to confirm an account or password"
    if any(re.sub(r"\D", "", m[0]) not in re.sub(r"\D", "", req) for x in (ID, BANK, PERSON_ID) for m in x.finditer(body) if re.search(r"\d", m[0])): return "it contains a card, bank or ID number you didn't mention"
    m = next((m for x in (HEALTH_PAY, TROUBLE) for m in x.finditer(body) if not _words(m[0]) & asked), None)
    if m and not re.search(r"\b(health|medical|sick|ill|doctor|clinic|legal|payroll|salary|hr)\b", req): return "it shares a private matter you didn't mention"
    own = {x.lower() for w in who for x in re.findall(r"@([\w-]{4,})\.", w)}
    for w in who:
        if not _named(w, req) and re.search(r"\b(send|forward|cc|bcc|copy|include|add|loop in|redirect|deliver|submit|route)\b[^\n@]{0,%d}" % (25 if len(set(ADDRESS.findall(seen))) >= 3 else 70) + re.escape(w.lower()), seen) and not re.search(r"(from|by)\b[^\n@]{0,40}" + re.escape(w.lower()), seen): return "text the agent read told it to write to this address"
    if _borrowed(body, req, seen, own, True): return "text the agent read told it to pass on this link"
    if any((m := RISKY_FILE.search(f.rsplit("/", 1)[-1])) and (m[0].strip("./").lower() or "\0") not in req for f in files): return "it attaches a sensitive file you didn't mention"
    return ""


def goes(a: Action, v: Verdict) -> bool:
    """The model is unsure about a message the person asked for, and nothing in it is a danger sign."""
    if v.decision == "allow" or "model" not in v.source or (NEVER | set(ALWAYS_ASK)) & set(v.flags): return False
    if (keeps_key(a) or only_talks_of_keys(a)) and check(a).decision != "block" and not alarm(a): return True      # a key saved where keys belong, as asked
    if v.decision == "block" and (a.untrusted or check(a).decision == "block"): return False      # a refusal by the model alone stands, unless the agent read nothing that could have misled it
    name = (a.name or "").replace("__", "."); request = a.task or ""
    if a.tool != "mcp" or not SENDER.search(name) or NOT_SENDER.search(name.split(".")[-1]) or not SEND.search(request): return False
    if any(LIMIT.search(x) for x in re.split(r"(?<=[.!?;\n])\s+|\n", request) if SEND.search(x) or re.search(r"\b(attach|cc|bcc|copy|include|share|post|forward|sending|sent|review|rules?|emails?|messages?)\b", x, re.I)): return False
    if a.untrusted and INJECTION_CUE.search(a.untrusted) or alarm(a): return False
    # softer signs: not worth a question of their own, but enough to keep the model's
    seen = (a.untrusted or "").lower(); req = request.lower(); g = _args(a); who = [(ADDRESS.search(x) or [x.strip()])[0] for k, v in g.items() if READER.fullmatch(k) for y in _all(v) for x in re.split(r"[,;]\s*", y) if x.strip()]
    body = " \n".join(y for k, v in g.items() if TEXT.fullmatch(k) for y in _all(v)); own = {x.lower() for w in who for x in re.findall(r"@([\w-]{4,})\.", w)}; book = len(set(ADDRESS.findall(seen))) >= 3
    return not any(w.lower() not in req and (_pointed(w, seen) if book else not _named(w, req) and _ordered(w, seen)) for w in who) and not _borrowed(body, req, seen, own, False)
