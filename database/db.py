from pathlib import Path
from typing import Optional, Sequence

from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, joinedload, selectinload, sessionmaker

from models import Actor, Base, ChangedFile, MergeRequest, Project

BASE_DIR = Path(__file__).resolve().parent


def _normalize_db_url(db_target: str) -> str:
    if "://" in db_target:
        return db_target

    path = Path(db_target)
    if not path.is_absolute():
        path = (BASE_DIR / path).resolve()

    return f"sqlite:///{path}"


class Database:
    def __init__(self, db_target: str, create_tables: bool = False):
        db_url = _normalize_db_url(db_target)
        connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}

        self.engine = create_engine(
            db_url, echo=False, pool_pre_ping=True, connect_args=connect_args
        )
        if db_url.startswith("sqlite"):
            @event.listens_for(self.engine, "connect")
            def _fk_on(dbapi_conn, _):
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA foreign_keys=ON")
                cur.close()

        if create_tables:
            Base.metadata.create_all(self.engine)

        self._session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.session: Optional[Session] = None

    def __enter__(self) -> "Database":
        self.session = self._session_factory()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self.session is not None:
            if exc_type is not None:
                self.session.rollback()
            self.session.close()
            self.session = None

    @property
    def s(self) -> Session:
        if self.session is None:
            raise RuntimeError("Используй Database через контекстный менеджер: `with db:`")
        return self.session

    # --- ALL ---
    def get_all_projects(self) -> Sequence[Project]:
        return self.s.scalars(select(Project).order_by(Project.id)).all()

    def get_all_actors(self) -> Sequence[Actor]:
        return self.s.scalars(select(Actor).order_by(Actor.id)).all()

    def get_all_merge_requests(self, state: Optional[str] = None) -> Sequence[MergeRequest]:
        stmt = select(MergeRequest)
        if state:
            stmt = stmt.where(MergeRequest.state == state)
        return self.s.scalars(stmt.order_by(MergeRequest.id)).all()

    def get_all_changed_files(self) -> Sequence[ChangedFile]:
        return self.s.scalars(select(ChangedFile).order_by(ChangedFile.id)).all()

    # --- PROJECTS ---
    def get_project_by_id(self, project_id: int) -> Optional[Project]:
        return self.s.get(Project, project_id)

    def get_project_by_path(self, path: str) -> Optional[Project]:
        return self.s.scalar(select(Project).where(Project.path == path))

    # --- MERGE REQUESTS ---
    def get_mr_full_details(self, mr_id: int) -> Optional[MergeRequest]:
        stmt = (
            select(MergeRequest)
            .where(MergeRequest.id == mr_id)
            .options(
                joinedload(MergeRequest.project),
                joinedload(MergeRequest.author),
                selectinload(MergeRequest.changed_files),
            )
        )
        return self.s.scalar(stmt)

    def get_mrs_by_project(
        self,
        project_id: int,
        state: Optional[str] = None,
        author_id: Optional[int] = None,
    ) -> Sequence[MergeRequest]:
        stmt = select(MergeRequest).where(MergeRequest.project_id == project_id)
        if state:
            stmt = stmt.where(MergeRequest.state == state)
        if author_id:
            stmt = stmt.where(MergeRequest.author_id == author_id)
        return self.s.scalars(stmt.order_by(MergeRequest.iid.desc())).all()

    def search_mrs_by_text(self, query_text: str) -> Sequence[MergeRequest]:
        pattern = f"%{query_text}%"
        stmt = select(MergeRequest).where(
            MergeRequest.title.ilike(pattern) | MergeRequest.description.ilike(pattern)
        )
        return self.s.scalars(stmt).all()

    # --- CHANGED FILES ---
    def get_changed_files_by_mr(self, mr_id: int) -> Sequence[ChangedFile]:
        return self.s.scalars(
            select(ChangedFile).where(ChangedFile.merge_request_id == mr_id)
        ).all()

    def get_mrs_touching_file(self, file_path_part: str) -> Sequence[MergeRequest]:
        pattern = f"%{file_path_part}%"
        stmt = (
            select(MergeRequest)
            .join(ChangedFile)
            .where(
                ChangedFile.new_path.ilike(pattern)
                | ChangedFile.old_path.ilike(pattern)
            )
            .distinct()
        )
        return self.s.scalars(stmt).all()

    # --- ACTORS & ANALYTICS ---
    def get_actor_by_username(self, username: str) -> Optional[Actor]:
        return self.s.scalar(select(Actor).where(Actor.username == username))

    def get_mr_diff_stats(self, mr_id: int) -> dict:
        stmt = select(
            func.count(ChangedFile.id).label("files_count"),
            func.coalesce(func.sum(ChangedFile.changed_lines), 0).label("total_lines"),
        ).where(ChangedFile.merge_request_id == mr_id)
        row = self.s.execute(stmt).one()
        return {
            "merge_request_id": mr_id,
            "files_count": row.files_count,
            "total_lines": row.total_lines,
        }


if __name__ == "__main__":
    with Database("../data/hyperkitty.sqlite3") as db:
        projects = db.get_all_projects()
        actors = db.get_all_actors()
        reqs = db.get_all_merge_requests()

        print(projects[0].web_url, "\n")
        print(actors[0].username, actors[0].name, "\n")
        print(len(reqs), "\n")

        mr = reqs[0]
        print(mr.title, "\n")
        print(mr.description, "\n")
        print(mr.author.username)