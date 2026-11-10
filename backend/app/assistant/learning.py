"""The assistant learns new wordings by itself (no page, nobody has to teach it).

Two signals, both from normal use:
  * clicks: after "Did you mean…", the button the user picks is what the
    question meant. Picked CLICK_VOTES times for the same wording → learned.
  * the AI (Level 2): when it reads the same wording the same way, sure,
    AI_VOTES times → learned, so that wording stops needing the AI.

A learned wording is stored with names / months / numbers as placeholders
(<customer>, <month>…), so it works for every customer, and Level 1 matches it
like one of its own examples. Only the first meaning learned for a wording is
kept; nothing is ever learned from a single click.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.assistant.intents import BY_NAME
from app.assistant.matcher import help_topics
from app.models.assistant_log import AssistantExample, AssistantQuestion
from app.models.business import Business

CLICK_VOTES = 2
AI_VOTES = 3
NEVER = {"small_talk"}


def _meaning(ask: dict) -> str | None:
    """A button's intent as we store it: "receivables", "help:app-password", or None."""
    intent = (ask or {}).get("intent")
    if intent == "help":
        topic = ((ask or {}).get("slots") or {}).get("topic")
        return f"help:{topic}" if topic in {t.slug for t in help_topics()} else None
    return intent if intent in BY_NAME and intent not in NEVER else None


def _worth_learning(text: str | None) -> bool:
    words = [w for w in (text or "").split() if not w.startswith("<")]
    return len(words) >= 2


def _learn(db: Session, business: Business, text: str, intent: str) -> bool:
    exists = db.query(AssistantExample.id).filter(AssistantExample.business_id == business.id,
                                                  AssistantExample.text == text).first()
    if exists:
        return False
    db.add(AssistantExample(business_id=business.id, text=text[:500], intent=intent))
    (db.query(AssistantQuestion)
     .filter(AssistantQuestion.business_id == business.id, AssistantQuestion.norm_text == text)
     .update({"status": "learned"}, synchronize_session=False))
    return True


def note_choice(db: Session, business: Business, question_id: str, ask: dict) -> bool:
    """The user picked a button right after a "Did you mean". True when a wording was learned."""
    meaning = _meaning(ask)
    try:
        qid = uuid.UUID(str(question_id))
    except ValueError:
        return False
    row = db.query(AssistantQuestion).filter(AssistantQuestion.id == qid,
                                             AssistantQuestion.business_id == business.id).first()
    if meaning is None or row is None or row.level != 3 or row.chosen_intent or not _worth_learning(row.norm_text):
        return False
    row.chosen_intent = meaning
    db.flush()
    votes = (db.query(AssistantQuestion)
             .filter(AssistantQuestion.business_id == business.id, AssistantQuestion.norm_text == row.norm_text,
                     AssistantQuestion.chosen_intent == meaning).count())
    learned = votes >= CLICK_VOTES and _learn(db, business, row.norm_text, meaning)
    db.commit()
    return learned


def note_ai(db: Session, business: Business, row: AssistantQuestion) -> bool:
    """A question the AI understood (sure). True when its wording was learned."""
    meaning = row.l2_intent
    if row.level != 2 or not meaning or meaning in NEVER or not _worth_learning(row.norm_text):
        return False
    votes = (db.query(AssistantQuestion)
             .filter(AssistantQuestion.business_id == business.id, AssistantQuestion.norm_text == row.norm_text,
                     AssistantQuestion.level == 2, AssistantQuestion.l2_intent == meaning).count())
    if votes < AI_VOTES:
        return False
    learned = _learn(db, business, row.norm_text, meaning)
    db.commit()
    return learned
