from __future__ import annotations

from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # telegram_user_id
    username: Mapped[Optional[str]] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    token: Mapped[Optional["UserToken"]] = relationship(back_populates="user", uselist=False)
    configs: Mapped[List["NotionConfig"]] = relationship(back_populates="user")
    day_plans: Mapped[List["DayPlan"]] = relationship(back_populates="user")
    habits: Mapped[List["Habit"]] = relationship(back_populates="user")
    habit_logs: Mapped[List["HabitLog"]] = relationship(back_populates="user")
    habit_dashboards: Mapped[List["HabitDashboard"]] = relationship(
        back_populates="user"
    )
    tasks: Mapped[List["Task"]] = relationship(back_populates="user")
    profile: Mapped[Optional["UserProfile"]] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    features: Mapped[List["UserFeature"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    projects: Mapped[List["Project"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    plan_drafts: Mapped[List["PlanDraft"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    inbox_items: Mapped[List["InboxItem"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    notes: Mapped[List["Note"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    reminders: Mapped[List["Reminder"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    note_notion_config: Mapped[Optional["NoteNotionConfig"]] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )


class UserProfile(Base):
    __tablename__ = "user_profiles"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    display_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Europe/Minsk")
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="ru")

    user: Mapped["User"] = relationship(back_populates="profile")


class UserFeature(Base):
    __tablename__ = "user_features"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    feature: Mapped[str] = mapped_column(String(32), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    user: Mapped["User"] = relationship(back_populates="features")


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_projects_user_name"),
        Index("ix_projects_user_active", "user_id", "is_archived"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    emoji: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    user: Mapped["User"] = relationship(back_populates="projects")
    tasks: Mapped[List["Task"]] = relationship(back_populates="project")
    notion_mappings: Mapped[List["ProjectNotionMapping"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )


class UserToken(Base):
    __tablename__ = "user_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id"), unique=True
    )
    encrypted_token: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user: Mapped["User"] = relationship(back_populates="token")


class NotionConfig(Base):
    __tablename__ = "notion_configs"
    __table_args__ = (
        UniqueConstraint("user_id", "database_id", name="uq_user_database"),
        Index("ix_notion_configs_user_active", "user_id", "is_active"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    database_id: Mapped[str] = mapped_column(String(36), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sync_ready: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    user: Mapped["User"] = relationship(back_populates="configs")
    field_mappings: Mapped[List["NotionFieldMapping"]] = relationship(
        back_populates="config", cascade="all, delete-orphan"
    )
    import_batches: Mapped[List["NotionImportBatch"]] = relationship(
        back_populates="config", cascade="all, delete-orphan"
    )
    project_mappings: Mapped[List["ProjectNotionMapping"]] = relationship(
        back_populates="config", cascade="all, delete-orphan"
    )


class ProjectNotionMapping(Base):
    __tablename__ = "project_notion_mappings"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "config_id", name="uq_project_mapping_project_config"
        ),
        UniqueConstraint(
            "config_id", "notion_project_page_id", name="uq_project_mapping_config_page"
        ),
        Index("ix_project_mapping_config_dirty", "config_id", "name_dirty"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    config_id: Mapped[int] = mapped_column(
        ForeignKey("notion_configs.id", ondelete="CASCADE"), nullable=False
    )
    notion_project_page_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True
    )
    name_dirty: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )

    project: Mapped["Project"] = relationship(back_populates="notion_mappings")
    config: Mapped["NotionConfig"] = relationship(back_populates="project_mappings")


class NotionFieldMapping(Base):
    __tablename__ = "notion_field_mappings"

    id: Mapped[int] = mapped_column(primary_key=True)
    config_id: Mapped[int] = mapped_column(
        ForeignKey("notion_configs.id", ondelete="CASCADE")
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    field_name: Mapped[str] = mapped_column(Text, nullable=False)
    field_type: Mapped[str] = mapped_column(String(20), nullable=False)
    extra_config: Mapped[Optional[dict]] = mapped_column(JSONB)

    config: Mapped["NotionConfig"] = relationship(back_populates="field_mappings")


class NotionImportBatch(Base):
    __tablename__ = "notion_import_batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    config_id: Mapped[int] = mapped_column(
        ForeignKey("notion_configs.id", ondelete="CASCADE"), nullable=False
    )
    mode: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    config: Mapped["NotionConfig"] = relationship(back_populates="import_batches")
    items: Mapped[List["NotionImportItem"]] = relationship(
        back_populates="batch", cascade="all, delete-orphan"
    )


class NotionImportItem(Base):
    __tablename__ = "notion_import_items"
    __table_args__ = (
        UniqueConstraint("batch_id", "task_id", name="uq_notion_import_item_task"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("notion_import_batches.id", ondelete="CASCADE"), nullable=False
    )
    task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    notion_page_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    batch: Mapped["NotionImportBatch"] = relationship(back_populates="items")


class SetupSession(Base):
    __tablename__ = "setup_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    state: Mapped[str] = mapped_column(String(50), nullable=False)
    data_json: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_user_completed", "user_id", "is_completed"),
        Index("ix_tasks_notion_page", "notion_page_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(Text, nullable=False)
    is_completed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    project_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    project_emoji: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    project_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), nullable=True
    )
    due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notion_page_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    notion_last_synced_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    notion_dirty: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    notion_project_dirty: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    is_archived: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user: Mapped["User"] = relationship(back_populates="tasks")
    project: Mapped[Optional["Project"]] = relationship(back_populates="tasks")


class Note(Base):
    __tablename__ = "notes"
    __table_args__ = (Index("ix_notes_user_created", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    notion_page_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    notion_dirty: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    notion_last_synced_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    user: Mapped["User"] = relationship(back_populates="notes")
    attachments: Mapped[List["InboxAttachment"]] = relationship(back_populates="note")
    inbox_items: Mapped[List["InboxItem"]] = relationship(back_populates="note")


class Reminder(Base):
    __tablename__ = "reminders"
    __table_args__ = (Index("ix_reminders_due", "status", "next_attempt_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="scheduled")
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="reminders")
    inbox_items: Mapped[List["InboxItem"]] = relationship(back_populates="reminder")


class InboxItem(Base):
    __tablename__ = "inbox_items"
    __table_args__ = (Index("ix_inbox_items_next", "user_id", "status", "created_at", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="pending")
    delete_after: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    task_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True
    )
    note_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("notes.id", ondelete="SET NULL"), nullable=True
    )
    reminder_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("reminders.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    user: Mapped["User"] = relationship(back_populates="inbox_items")
    note: Mapped[Optional["Note"]] = relationship(back_populates="inbox_items")
    reminder: Mapped[Optional["Reminder"]] = relationship(back_populates="inbox_items")
    attachments: Mapped[List["InboxAttachment"]] = relationship(
        back_populates="item", cascade="all, delete-orphan"
    )


class InboxAttachment(Base):
    __tablename__ = "inbox_attachments"
    __table_args__ = (Index("ix_inbox_attachments_note", "note_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(
        ForeignKey("inbox_items.id", ondelete="CASCADE"), nullable=False
    )
    note_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("notes.id", ondelete="SET NULL"), nullable=True
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    content_bytes: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    notion_block_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    item: Mapped["InboxItem"] = relationship(back_populates="attachments")
    note: Mapped[Optional["Note"]] = relationship(back_populates="attachments")


class NoteNotionConfig(Base):
    __tablename__ = "note_notion_configs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    database_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title_field: Mapped[str] = mapped_column(Text, nullable=False)
    content_field: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    user: Mapped["User"] = relationship(back_populates="note_notion_config")


class DayPlan(Base):
    __tablename__ = "day_plans"
    __table_args__ = (
        Index("ix_day_plans_user_date", "user_id", "plan_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    plan_date: Mapped[date] = mapped_column(Date, nullable=False)
    day_label: Mapped[str] = mapped_column(String(20), nullable=False)
    message_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    user: Mapped["User"] = relationship(back_populates="day_plans")
    blocks: Mapped[List["PlanBlock"]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
        order_by="PlanBlock.position",
    )


class PlanDraft(Base):
    __tablename__ = "plan_drafts"
    __table_args__ = (
        UniqueConstraint("user_id", "plan_date", name="uq_plan_drafts_user_date"),
        Index("ix_plan_drafts_source", "user_id", "chat_id", "source_message_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    plan_date: Mapped[date] = mapped_column(Date, nullable=False)
    day_label: Mapped[str] = mapped_column(String(20), nullable=False)
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    raw_plan: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_message_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    preview_message_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    blocks_json: Mapped[list[dict]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    validation_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    user: Mapped["User"] = relationship(back_populates="plan_drafts")


class PlanBlock(Base):
    __tablename__ = "plan_blocks"

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("day_plans.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    time_label: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    position: Mapped[int] = mapped_column(Integer, default=0)

    plan: Mapped["DayPlan"] = relationship(back_populates="blocks")
    items: Mapped[List["PlanItem"]] = relationship(
        back_populates="block",
        cascade="all, delete-orphan",
        order_by="PlanItem.position",
    )


class PlanItem(Base):
    __tablename__ = "plan_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    block_id: Mapped[int] = mapped_column(ForeignKey("plan_blocks.id", ondelete="CASCADE"))
    text: Mapped[str] = mapped_column(Text, nullable=False)
    task_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True
    )
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False)
    position: Mapped[int] = mapped_column(Integer, default=0)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, server_default="main")
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    sub_items: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")

    block: Mapped["PlanBlock"] = relationship(back_populates="items")


class Habit(Base):
    __tablename__ = "habits"
    __table_args__ = (
        Index("ix_habits_user_status", "user_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    emoji: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="active"
    )
    tracking_type: Mapped[str] = mapped_column(String(20), nullable=False)
    tracking_mode: Mapped[str] = mapped_column(String(20), nullable=False)
    primary_metric_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    primary_unit: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    goal_type: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="optional"
    )
    goal_target: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user: Mapped["User"] = relationship(back_populates="habits")
    logs: Mapped[List["HabitLog"]] = relationship(
        back_populates="habit", cascade="all, delete-orphan"
    )


class HabitLog(Base):
    __tablename__ = "habit_logs"
    __table_args__ = (
        UniqueConstraint("habit_id", "log_date", name="uq_habit_logs_habit_date"),
        Index("ix_habit_logs_user_date", "user_id", "log_date"),
        Index("ix_habit_logs_habit_date", "habit_id", "log_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    habit_id: Mapped[int] = mapped_column(
        ForeignKey("habits.id", ondelete="CASCADE")
    )
    log_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="in_progress"
    )
    primary_value: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    primary_unit: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    text_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user: Mapped["User"] = relationship(back_populates="habit_logs")
    habit: Mapped["Habit"] = relationship(back_populates="logs")


class HabitDashboard(Base):
    __tablename__ = "habit_dashboards"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "dashboard_date",
            name="uq_habit_dashboards_user_date",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    dashboard_date: Mapped[date] = mapped_column(Date, nullable=False)
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user: Mapped["User"] = relationship(back_populates="habit_dashboards")
