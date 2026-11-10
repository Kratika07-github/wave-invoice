"""Try the chat assistant's Level 2 (LLM) on tricky questions, with your real key.

    cd backend && source venv/bin/activate && python scripts/assistant_level2_check.py

Sends ~40 short questions (no customer data, only the question text) to the
model in ASSISTANT_LLM_PROVIDER / ASSISTANT_LLM_MODEL and prints how many it
understood, tokens per question and time. Free plans have per-minute limits,
so it pauses ~7 seconds between calls (about 3 minutes in all); Ctrl+C stops it
and still prints the result so far.
"""

import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.assistant import llm_intent  # noqa: E402

# (question, what it should map to). A tuple = any of these; "help" = any guide; None = not about the app.
CASES = [
    ("koi invoice overdue hai kya", "overdue_invoices"),
    ("list all late invoices for plain co", ("overdue_invoices", "invoice_list")),
    ("payment late wale clients", "overdue_invoices"),
    ("anything pending from ai side", "approval_pending"),
    ("mujhe kaunsi invoices approve karni hai aaj", "approval_pending"),
    ("pcb apps ka koi bill hai kya", "invoice_list"),
    ("kitni invoices draft me padi hai", "invoice_list"),
    ("trash me kya hai", "archived_invoices"),
    ("inv 3 ka total kitna hai", "invoice_detail"),
    ("INV-0001 banane me kaunse documents use hue", "invoice_sources"),
    ("abhi tak kaunsi timesheets nahi mili", "timesheets_missing"),
    ("kis timesheet me dikkat hai", "timesheets_need_input"),
    ("priya ka invoice bana ki nahi", "why_not_billed"),
    ("why didn't jamal get invoiced", "why_not_billed"),
    ("kavya ne october me kitna kaam kiya", "hours_worked"),
    ("overtime kitna hua is mahine", "hours_worked"),
    ("emails se kuch aaya kya", "email_intake"),
    ("total kitna paisa bahar pada hai", "receivables"),
    ("softcom pe kitna due hai", "receivables"),
    ("brite line ka hisaab kitab", ("receivables", "customer_details")),
    ("90 din se purane bills ka paisa", "aging"),
    ("pichle hafte kis ne paisa diya", "payments_received"),
    ("har customer ka is mahine ka bill", "month_summary"),
    ("arjun ka hourly kya hai", "consultant_rate"),
    ("brightline ka payment kitne din me aata hai", "customer_terms"),
    ("pcb ki invoice kis email pe bhejte hai", "customer_terms"),
    ("is mahine kiska contract end ho raha hai", "contract_expiry"),
    ("softcom ka phone number", "customer_details"),
    ("kaun kaun se PO pade hai", "documents"),
    ("invoice ka pdf kaise download kare", "help"),
    ("gmail ka password kahan se milega app ke liye", "help"),
    ("reject karne ke baad invoice kahan jaati hai", "help"),
    ("good morning", "small_talk"),
    ("tell me a joke", None),
    ("aaj mausam kaisa hai", None),
]


def ok(got: str | None, want) -> bool:
    if want == "help":
        return bool(got) and got.startswith("help:")
    if isinstance(want, tuple):
        return got in want
    return got == want


def main() -> None:
    if not llm_intent.is_enabled():
        print("Level 2 is off: set GROQ_API_KEY (and ASSISTANT_LLM_PROVIDER=groq) in backend/.env")
        return
    print(f"Provider: {llm_intent.provider()}  model: {llm_intent.model()}\n")
    right, tokens, secs, errors = 0, [], [], 0
    try:
        for q, want in CASES:
            t0 = time.time()
            try:
                g = llm_intent.guess(q, date.today())
            except llm_intent.Unavailable as exc:
                if " 429" in str(exc):  # per-minute limit: wait it out and try once more
                    print(f"  (rate limit, waiting 60s) {q!r}")
                    time.sleep(60)
                    try:
                        t0 = time.time()
                        g = llm_intent.guess(q, date.today())
                    except llm_intent.Unavailable as exc2:
                        errors += 1
                        print(f"  ERROR  {q!r}: {str(exc2)[:120]}")
                        continue
                else:
                    errors += 1
                    print(f"  ERROR  {q!r}: {str(exc)[:120]}")
                    continue
            secs.append(time.time() - t0)
            tokens.append(g.tokens)
            good = ok(g.intent, want)
            right += good
            print(f"  {'ok  ' if good else 'MISS'}  {q!r} -> {g.intent} (sure={g.sure}, {g.tokens} tokens)"
                  + ("" if good else f"   wanted {want}"))
            time.sleep(7)  # free plan: ~8,000 tokens a minute, ~800 per question
    except KeyboardInterrupt:
        print("\nStopped.")
    n = len(tokens)
    if n:
        print(f"\nUnderstood {right}/{n} = {100 * right / n:.0f}%   errors: {errors}")
        print(f"Tokens per question: avg {sum(tokens) / len(tokens):.0f}, max {max(tokens)}")
        print(f"Time per question: avg {sum(secs) / len(secs):.1f}s, max {max(secs):.1f}s")


if __name__ == "__main__":
    main()
