"""Compose 또는 pgserver의 시험 Postgres에 격리된 DB를 만든다."""
import os
import re
import tempfile
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parent.parent


class TestDB:
    def __init__(self):
        has_port = "MARONG_TEST_DB_PORT" in os.environ
        has_project = "COMPOSE_PROJECT_NAME" in os.environ
        if has_port != has_project:
            raise ValueError("Set both MARONG_TEST_DB_PORT and COMPOSE_PROJECT_NAME, or neither")
        self._compose = has_port
        if not self._compose:
            import pgserver

            self.dir = tempfile.mkdtemp(prefix="marong-pg-")
            self.srv = pgserver.get_server(self.dir, cleanup_mode="delete")
            try:
                with psycopg.connect(self.srv.get_uri(), autocommit=True) as c:
                    c.execute("CREATE DATABASE marong")
                self.admin_url = self.srv.get_uri("marong")
                self.apply_schema()
                self.app_url = self.admin_url.replace("postgres:@", "marong@", 1)
            except BaseException:
                self.srv.cleanup()
                raise
            return
        port = int(os.environ["MARONG_TEST_DB_PORT"])
        project = os.environ["COMPOSE_PROJECT_NAME"]
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", project):
            raise ValueError("Invalid COMPOSE_PROJECT_NAME")
        if not 35400 <= port <= 35499:
            raise ValueError("MARONG_TEST_DB_PORT must be in 35400-35499")
        self.srv = self
        self._port = port
        self._admin = psycopg.connect(self.get_uri(), autocommit=True)
        try:
            if self._admin.execute("SHOW cluster_name").fetchone()[0] != f"marong_test_{project}":
                raise RuntimeError("Not the dedicated Compose test database")
            # Roles and some test database names are cluster-wide: serialize test instances.
            self._admin.execute("SET lock_timeout = '5s'")
            self._admin.execute("SELECT pg_advisory_lock(78123001)")
            self._admin.execute("SET lock_timeout = 0")
            self._admin.execute("CREATE TABLE IF NOT EXISTS public.marong_test_lease (roles text[] NOT NULL)")
            previous = self._admin.execute("SELECT roles FROM public.marong_test_lease").fetchone()
            if previous:
                self._roles = set(previous[0])
                self._cleanup()
                del self._roles
            existing = self._admin.execute("SELECT datname FROM pg_database WHERE datname IN ('marong', 'marong_pet')").fetchall()
            if existing:
                raise RuntimeError("Test databases already exist; inspect them before resetting the test volume")
            self._roles = {row[0] for row in self._admin.execute("SELECT rolname FROM pg_roles")}
            self._admin.execute("INSERT INTO public.marong_test_lease VALUES (%s)", (list(self._roles),))
            self._admin.execute("CREATE DATABASE marong")
            self.admin_url = self.get_uri("marong")
            self.apply_schema()
            self.app_url = self.admin_url.replace("postgres:@", "marong@", 1)
        except BaseException:
            if hasattr(self, "_roles"):
                self.close()
            else:
                self._admin.close()
            raise

    def get_uri(self, database="postgres"):
        host = os.environ.get("MARONG_TEST_DB_HOST", "127.0.0.1")
        if host not in ("127.0.0.1", "db"):
            raise ValueError("Invalid MARONG_TEST_DB_HOST")
        return f"postgresql://postgres:@{host}:{self._port}/{database}"

    def apply_schema(self) -> None:
        self.apply_sql(ROOT / "marong" / "schema.sql")

    def apply_sql(self, *files: Path) -> None:
        with psycopg.connect(self.admin_url, autocommit=True) as c:
            for path in files:
                c.execute(path.read_text(encoding="utf-8"))

    def apply_unified_prerequisites(self) -> None:
        bot = ROOT / "marong" / "migrations"
        call = ROOT / "marong" / "call" / "migrations"
        self.apply_sql(
            call.parent / "schema.sql",
            *sorted(call.glob("00[2-4]_*.sql")),
            *sorted(bot.glob("01[0-3]_*.sql")),
            *sorted(call.glob("00[5-6]_*.sql")),
            *sorted(bot.glob("01[4-8]_*.sql")),
            call / "007_call_cost.sql",
            bot / "019_persona.sql",
        )

    def apply_unified(self) -> None:
        self.apply_sql(
            ROOT / "marong" / "migrations" / "020_unified.sql",
            ROOT / "marong" / "call" / "migrations" / "008_unified.sql",
        )

    def apply_usage_limit(self) -> None:
        self.apply_sql(
            ROOT / "marong" / "migrations" / "021_usage_limit.sql",
            ROOT / "marong" / "call" / "migrations" / "009_usage_limit.sql",
        )

    def apply_pet_app_prerequisites(self) -> None:
        self.apply_usage_limit()
        self.apply_sql(ROOT / "marong" / "call" / "migrations" / "010_call_connect.sql")

    def apply_pet_app(self) -> None:
        self.apply_sql(ROOT / "marong" / "migrations" / "022_pet_app.sql")

    def apply_marong_outfit(self) -> None:
        self.apply_sql(ROOT / "marong" / "migrations" / "025_marong_outfit.sql")

    def apply_admin(self) -> None:
        self.apply_sql(ROOT / "marong" / "call" / "migrations" / "011_admin_month.sql")

    def admin(self, sql: str, params=()) -> list[tuple]:
        """슈퍼유저로 읽기(시험 확인용)."""
        with psycopg.connect(self.admin_url, autocommit=True) as c:
            cur = c.execute(sql, params)
            return cur.fetchall() if cur.description else []

    def close(self) -> None:
        if not self._compose:
            self.srv.cleanup()
            return
        if self._admin.closed:
            return
        try:
            self._cleanup()
        finally:
            self._admin.close()  # releases the advisory lock even if cleanup fails

    def _cleanup(self) -> None:
        for name in ("marong_pet", "marong"):
            self._admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
        roles = {row[0] for row in self._admin.execute("SELECT rolname FROM pg_roles")} - self._roles
        for role in sorted(roles):
            self._admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
        self._admin.execute("DELETE FROM public.marong_test_lease")
