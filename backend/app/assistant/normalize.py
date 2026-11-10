"""Make questions comparable: lower case, no punctuation, common Hinglish /
English spellings folded to one form ("nhi", "nahin" -> "nahi")."""

from __future__ import annotations

import re

# word -> canonical word. Only spelling variants of the same word; meaning
# (synonyms) is handled by the intents' keywords and examples.
SPELLING = {
    "nhi": "nahi", "nahin": "nahi", "nai": "nahi", "nahi.": "nahi", "ni": "nahi",
    "kyu": "kyun", "kyon": "kyun", "kiu": "kyun", "q": "kyun",
    "btao": "batao", "bta": "batao", "bata": "batao", "batado": "batao", "bataao": "batao", "btana": "batao",
    "dikha": "dikhao", "dikhado": "dikhao", "dikhaao": "dikhao", "dikhana": "dikhao", "dikhai": "dikhao",
    "kitne": "kitna", "kitni": "kitna", "ktna": "kitna", "kitn": "kitna",
    "kaun": "kaunse", "kon": "kaunse", "konse": "kaunse", "kaunsi": "kaunse", "konsi": "kaunse", "kaunsa": "kaunse",
    "konsa": "kaunse", "kaunse": "kaunse", "kis": "kis", "kiski": "kiska", "kiske": "kiska",
    "mahina": "mahine", "mahinay": "mahine", "mahiney": "mahine", "month": "month", "months": "month",
    "pichle": "pichle", "pichhle": "pichle", "pichla": "pichle", "pichli": "pichle", "pichhla": "pichle",
    "iss": "is", "es": "is",
    "bil": "bill", "bills": "bill", "billz": "bill", "biling": "billing",
    "invoices": "invoice", "invoce": "invoice", "invoic": "invoice", "invioce": "invoice", "invoics": "invoice",
    "timesheets": "timesheet", "timesheeet": "timesheet", "time-sheet": "timesheet", "ts": "timesheet",
    "payments": "payment", "paymnt": "payment", "pymt": "payment",
    "customers": "customer", "clients": "client", "custmer": "customer",
    "consultants": "consultant", "consultnt": "consultant",
    "pls": "please", "plz": "please",
    "hai?": "hai", "h": "hai", "hain": "hai", "he": "hai",
    "ka": "ka", "ki": "ki", "ke": "ke",
    "approval": "approve", "approvals": "approve", "approved": "approve", "approving": "approve", "approves": "approve",
    "overdu": "overdue", "ovedue": "overdue",
    "recievable": "receivable", "receivables": "receivable",
    "archieve": "archive", "archived": "archive", "archieved": "archive", "archives": "archive",
    "restored": "restore", "rejected": "reject",
    "hrs": "hours", "hr": "hours", "ghante": "ghanta", "ghanton": "ghanta",
    "emails": "email", "mails": "mail", "e-mail": "email",
    "pmt": "payment", "amt": "amount",
    "didnt": "did not", "didn't": "did not", "dont": "do not", "don't": "do not", "doesnt": "does not",
    "havent": "have not", "haven't": "have not", "isnt": "is not", "wasnt": "was not", "cant": "can not",
}

_PUNCT = re.compile(r"[^\w<>\s/₹$.-]+", re.UNICODE)
_SPACES = re.compile(r"\s+")


def normalize(text: str) -> str:
    t = (text or "").lower().replace("’", "'").replace("`", "'")
    t = _PUNCT.sub(" ", t)
    t = t.replace("?", " ").replace("!", " ")
    words = []
    for w in _SPACES.split(t):
        w = w.strip(".-")
        if not w:
            continue
        words.append(SPELLING.get(w, w))
    return " ".join(words)


def tokens(text: str) -> list[str]:
    return [w for w in normalize(text).split() if w]
