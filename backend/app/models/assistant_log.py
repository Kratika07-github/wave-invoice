"""What people ask the in-app assistant, and what it learned from them
(Phase 2 of the chatbot). Nothing here is shown in the app.

Only the question text and what the assistant made of it are kept: no answer
data, no user. The assistant learns a wording by itself (app/assistant/learning.py)
when people keep picking the same "Did you mean" button for it, or when the AI
keeps reading it the same way; learned wordings are then understood without AI.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

# status: "new", or "learned" once its wording became an example
QUESTION_STATUSES = ("new", "learned")


class AssistantQuestion(Base):
    __tablename__ = "assistant_question_log"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question: Mapped[str] = mapped_column(String(500), nullable=False)
    level: Mapped[int] = mapped_column(Integer, nullable=False)  # 1 own matcher, 2 with the LLM, 3 not understood
    intent: Mapped[str | None] = mapped_column(String(60), nullable=True)  # what was answered
    l1_intent: Mapped[str | None] = mapped_column(String(60), nullable=True)  # our matcher's closest guess
    l2_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    l2_intent: Mapped[str | None] = mapped_column(String(80), nullable=True)
    l2_error: Mapped[str | None] = mapped_column(String(200), nullable=True)
    l2_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    norm_text: Mapped[str | None] = mapped_column(String(500), nullable=True)  # with <customer>, <month>... placeholders
    chosen_intent: Mapped[str | None] = mapped_column(String(80), nullable=True)  # "Did you mean" button the user then picked
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="new")
    taught_intent: Mapped[str | None] = mapped_column(String(80), nullable=True)
    asked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)


class AssistantExample(Base):
    """A learned wording: `text` (normalised, names as <customer> etc.) means
    `intent` (an intent name or "help:<guide>")."""

    __tablename__ = "assistant_examples"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    text: Mapped[str] = mapped_column(String(500), nullable=False)
    intent: Mapped[str] = mapped_column(String(80), nullable=False)
    question_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assistant_question_log.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
