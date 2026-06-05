from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, Text, String, func
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class ChangeType(str, enum.Enum):
    new          = "new"
    amendment    = "amendment"
    commencement = "commencement"
    correction   = "correction"
    revision     = "revision"
    unknown      = "unknown"


class IngestionMode(str, enum.Enum):
    full        = "full"
    incremental = "incremental"


class RunStatus(str, enum.Enum):
    running  = "running"
    complete = "complete"
    failed   = "failed"


class Legislation(Base):
    __tablename__ = "legislation"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    identifier: Mapped[str] = mapped_column(String(300), unique=True, nullable=False, index=True)
    legislation_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    year: Mapped[int | None] = mapped_column(Integer, index=True)
    number: Mapped[str | None] = mapped_column(String(50))
    title: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str | None] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)
    subject: Mapped[str | None] = mapped_column(Text)

    enacted_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_updated: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    in_force_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    section_count: Mapped[int] = mapped_column(Integer, default=0)
    has_schedules: Mapped[bool] = mapped_column(Boolean, default=False)
    versions_available: Mapped[int] = mapped_column(Integer, default=1)

    document_url: Mapped[str | None] = mapped_column(Text)
    data_xml_url: Mapped[str | None] = mapped_column(Text)
    available_formats: Mapped[list] = mapped_column(JSONB, default=list)

    # I use SHA-256 of raw XML to detect content changes cheaply
    content_hash: Mapped[str | None] = mapped_column(String(64))
    # I store a weighted tsvector for PostgreSQL full-text search
    search_vector: Mapped[str | None] = mapped_column(TSVECTOR)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    versions: Mapped[list[LegislationVersion]] = relationship(
        "LegislationVersion", back_populates="legislation", cascade="all, delete-orphan",
        order_by="LegislationVersion.captured_at.desc()"
    )
    sections: Mapped[list[LegislationSection]] = relationship(
        "LegislationSection", back_populates="legislation", cascade="all, delete-orphan",
        order_by="LegislationSection.order_index"
    )
    changes: Mapped[list[ChangeHistory]] = relationship(
        "ChangeHistory", back_populates="legislation", cascade="all, delete-orphan",
        order_by="ChangeHistory.change_date.desc()"
    )

    __table_args__ = (
        Index("ix_legislation_type_year", "legislation_type", "year"),
        Index("ix_legislation_fts", "search_vector", postgresql_using="gin"),
    )

    def __repr__(self) -> str:
        return f"<Legislation {self.identifier!r}: {self.title[:60]!r}>"


class LegislationVersion(Base):
    # I keep raw XML so I can replay the full history of any document
    __tablename__ = "legislation_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    legislation_id: Mapped[int] = mapped_column(Integer, ForeignKey("legislation.id", ondelete="CASCADE"), nullable=False, index=True)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    raw_xml: Mapped[str | None] = mapped_column(Text)
    metadata_snapshot: Mapped[dict] = mapped_column(JSONB, default=dict)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    legislation: Mapped[Legislation] = relationship("Legislation", back_populates="versions")


class LegislationSection(Base):
    # I chunk each document into sections so they can be embedded independently
    __tablename__ = "legislation_sections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    legislation_id: Mapped[int] = mapped_column(Integer, ForeignKey("legislation.id", ondelete="CASCADE"), nullable=False, index=True)
    section_ref: Mapped[str | None] = mapped_column(Text)
    section_number: Mapped[str | None] = mapped_column(Text)
    section_title: Mapped[str | None] = mapped_column(Text)
    section_type: Mapped[str | None] = mapped_column(Text)
    content: Mapped[str | None] = mapped_column(Text)
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    parent_section_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("legislation_sections.id", ondelete="SET NULL"), nullable=True)

    legislation: Mapped[Legislation] = relationship("Legislation", back_populates="sections")
    subsections: Mapped[list[LegislationSection]] = relationship("LegislationSection", back_populates="parent_section")
    parent_section: Mapped[LegislationSection | None] = relationship("LegislationSection", back_populates="subsections", remote_side="LegislationSection.id")


class ChangeHistory(Base):
    __tablename__ = "change_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    legislation_id: Mapped[int] = mapped_column(Integer, ForeignKey("legislation.id", ondelete="CASCADE"), nullable=False, index=True)
    change_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    change_type: Mapped[str] = mapped_column(String(50), default=ChangeType.unknown.value)
    description: Mapped[str | None] = mapped_column(Text)
    old_hash: Mapped[str | None] = mapped_column(String(64))
    new_hash: Mapped[str | None] = mapped_column(String(64))
    diff_data: Mapped[dict] = mapped_column(JSONB, default=dict)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    legislation: Mapped[Legislation] = relationship("Legislation", back_populates="changes")


class IngestionRun(Base):
    __tablename__ = "ingestion_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    mode: Mapped[str] = mapped_column(String(50), default=IngestionMode.full.value)
    status: Mapped[str] = mapped_column(String(50), default=RunStatus.running.value)
    documents_processed: Mapped[int] = mapped_column(Integer, default=0)
    updates_detected: Mapped[int] = mapped_column(Integer, default=0)
    unchanged: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    legislation_types: Mapped[list] = mapped_column(JSONB, default=list)
    error_details: Mapped[list] = mapped_column(JSONB, default=list)
