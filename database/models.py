from typing import List, Optional

from sqlalchemy import (
    Boolean,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    relationship,
    sessionmaker,
)


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"

    # Внешний ID проекта (например, из GitLab), автоинкремент не нужен
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    path: Mapped[str] = mapped_column(String, nullable=False)
    web_url: Mapped[str] = mapped_column(String, nullable=False)

    merge_requests: Mapped[List["MergeRequest"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )


class Actor(Base):
    __tablename__ = "actors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    username: Mapped[Optional[str]] = mapped_column(String)
    name: Mapped[Optional[str]] = mapped_column(String)
    actor_type: Mapped[str] = mapped_column(String, nullable=False, default="user")
    web_url: Mapped[Optional[str]] = mapped_column(String)

    authored_merge_requests: Mapped[List["MergeRequest"]] = relationship(
        back_populates="author"
    )


class MergeRequest(Base):
    __tablename__ = "merge_requests"
    __table_args__ = (
        UniqueConstraint("project_id", "iid", name="uq_mr_project_iid"),
        Index("idx_mr_project", "project_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    iid: Mapped[int] = mapped_column(Integer, nullable=False)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    state: Mapped[Optional[str]] = mapped_column(String)  # open, closed, merged
    author_id: Mapped[Optional[int]] = mapped_column(ForeignKey("actors.id"))
    author_name: Mapped[Optional[str]] = mapped_column(String)
    author_type: Mapped[Optional[str]] = mapped_column(String)
    web_url: Mapped[Optional[str]] = mapped_column(String)

    project: Mapped["Project"] = relationship(back_populates="merge_requests")
    author: Mapped[Optional["Actor"]] = relationship(
        back_populates="authored_merge_requests"
    )
    changed_files: Mapped[List["ChangedFile"]] = relationship(
        back_populates="merge_request", cascade="all, delete-orphan"
    )


class ChangedFile(Base):
    __tablename__ = "changed_files"
    __table_args__ = (Index("idx_files_mr", "merge_request_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merge_request_id: Mapped[int] = mapped_column(
        ForeignKey("merge_requests.id", ondelete="CASCADE"), nullable=False
    )
    old_path: Mapped[Optional[str]] = mapped_column(String)
    new_path: Mapped[Optional[str]] = mapped_column(String)
    new_file: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    renamed_file: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    deleted_file: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    changed_lines: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    diff: Mapped[Optional[str]] = mapped_column(Text)

    merge_request: Mapped["MergeRequest"] = relationship(
        back_populates="changed_files"
    )


def init_db(db_url: str) -> sessionmaker:
    """Создаёт движок PostgreSQL, все таблицы/индексы и возвращает фабрику сессий."""
    engine = create_engine(db_url, echo=False, pool_pre_ping=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)