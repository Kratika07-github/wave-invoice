"""What the chat assistant didn't understand: a report from its question log.

    cd backend && source venv/bin/activate && python scripts/assistant_log_report.py [days]

Reads assistant_question_log (only this computer's database, nothing is sent
anywhere) for the last N days (default 30) and prints:
  * how many questions were answered by our own matcher (Level 1), needed the
    AI (Level 2) or weren't understood (Level 3);
  * the questions it didn't understand, most asked first, with its closest
    guess and the "Did you mean" button people picked (if any);
  * the questions that needed the AI and haven't been learned yet.
Paste the output back in chat: those wordings become new examples / intents,
so next time they're answered by Level 1 without the AI.

Questions may contain customer or consultant names: share the output only
while the app has dummy data.
"""

import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import SessionLocal  # noqa: E402
from app.models.assistant_log import AssistantExample, AssistantQuestion  # noqa: E402


def main() -> None:
    days = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 30
    since = datetime.now(timezone.utc) - timedelta(days=days)
    db = SessionLocal()
    try:
        rows = (db.query(AssistantQuestion).filter(AssistantQuestion.asked_at >= since)
                .order_by(AssistantQuestion.asked_at).all())
        learned = db.query(AssistantExample).count()
    finally:
        db.close()
    if not rows:
        print(f"No questions in the last {days} days.")
        return
    levels = Counter(r.level for r in rows)
    total = len(rows)
    print(f"Last {days} days: {total} typed questions")
    for lv, name in ((1, "answered by own matcher (Level 1)"), (2, "needed the AI (Level 2)"), (3, "not understood (Level 3)")):
        print(f"  {name:38} {levels.get(lv, 0):4}  ({levels.get(lv, 0) * 100 // total}%)")
    ai_fail = sum(1 for r in rows if r.l2_error)
    print(f"  AI errors / limits hit                 {ai_fail:4}")
    print(f"  wordings learned so far (all time)     {learned:4}")

    def group(sel):
        g = defaultdict(list)
        for r in sel:
            g[(r.norm_text or r.question).strip().lower()].append(r)
        return sorted(g.items(), key=lambda kv: -len(kv[1]))

    misses = [r for r in rows if r.level == 3 and r.status != "learned"]
    print(f"\n=== NOT UNDERSTOOD ({len(misses)}) ===")
    print("times | question | closest guess (ours / AI) | button picked")
    for _, rs in group(misses)[:60]:
        r = rs[-1]
        picked = next((x.chosen_intent for x in reversed(rs) if x.chosen_intent), "-")
        ai = r.l2_intent or ("err" if r.l2_error else "-")
        print(f"{len(rs):5} | {r.question[:90]} | {r.l1_intent or '-'} / {ai} | {picked}")

    needed_ai = [r for r in rows if r.level == 2 and r.status != "learned"]
    print(f"\n=== NEEDED THE AI, NOT LEARNED YET ({len(needed_ai)}) ===")
    print("times | question | AI read it as | our closest guess")
    for _, rs in group(needed_ai)[:60]:
        r = rs[-1]
        print(f"{len(rs):5} | {r.question[:90]} | {r.l2_intent or '-'} | {r.l1_intent or '-'}")


if __name__ == "__main__":
    main()
