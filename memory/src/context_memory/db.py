import hashlib
from contextlib import contextmanager

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import sql
from psycopg.rows import dict_row

from .config import CODE, Settings
from .contracts import Principal


@contextmanager
def scoped(settings: Settings, principal: Principal, *, repeatable=False):
    with psycopg.connect(settings.dsn(), row_factory=dict_row) as conn:
        with conn.transaction():
            if repeatable:
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            for key, value in [
                ("app.tenant", principal.tenant),
                ("app.subject", principal.subject),
                ("app.groups", principal.groups),
            ]:
                conn.execute("SELECT set_config(%s,%s,true)", (key, value))
            yield conn


def migrate(settings):
    migration = (CODE / "migrations/001_memory.sql").read_text()
    checksum = hashlib.sha256(migration.encode()).hexdigest()
    with psycopg.connect(
        settings.dsn("admin"), autocommit=True, row_factory=dict_row
    ) as conn:
        for role, secret in [
            ("memory_app", settings.app_password),
            ("graph_runtime", settings.graph_password),
        ]:
            if not conn.execute(
                "SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)
            ).fetchone():
                conn.execute(
                    sql.SQL(
                        "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS PASSWORD {}"
                    ).format(
                        sql.Identifier(role), sql.Literal(secret.get_secret_value())
                    )
                )
        exists = conn.execute(
            "SELECT to_regclass('app.schema_migrations') name"
        ).fetchone()["name"]
        if not exists:
            with conn.transaction():
                conn.execute(migration, prepare=False)
                conn.execute(
                    "INSERT INTO app.schema_migrations(version,checksum) VALUES(1,%s)",
                    (checksum,),
                )
        else:
            recorded = conn.execute(
                "SELECT checksum FROM app.schema_migrations WHERE version=1"
            ).fetchone()
            if recorded["checksum"] != checksum:
                raise RuntimeError(
                    "Migration checksum changed; add a new migration instead"
                )
        conn.execute("CREATE SCHEMA IF NOT EXISTS langgraph")
    with psycopg.connect(
        settings.dsn("admin"),
        autocommit=True,
        prepare_threshold=0,
        options="-c search_path=langgraph,public",
        row_factory=dict_row,
    ) as conn:
        PostgresSaver(conn).setup()
        conn.execute("GRANT USAGE ON SCHEMA langgraph TO graph_runtime")
        conn.execute(
            "REVOKE INSERT,UPDATE,DELETE ON langgraph.checkpoint_migrations FROM graph_runtime"
        )
        conn.execute("GRANT SELECT ON ALL TABLES IN SCHEMA langgraph TO graph_runtime")
        conn.execute(
            "GRANT INSERT,UPDATE,DELETE ON langgraph.checkpoints,langgraph.checkpoint_blobs,langgraph.checkpoint_writes TO graph_runtime"
        )
    seed(settings)


def seed(settings):
    docs = [
        (
            "acme",
            "BILLING-7",
            3,
            "billing",
            "Duplicate renewal billing review",
            "A suspected duplicate charge requires invoice verification and billing review. A past review is not approval for a new refund.",
        ),
        (
            "acme",
            "BILLING-7",
            2,
            "billing",
            "Old renewal guidance",
            "Old guidance: route duplicate invoice cases to the legacy queue.",
        ),
        (
            "acme",
            "LEGAL-9",
            1,
            "legal",
            "Private contract note",
            "Contract escalation restricted to the legal group.",
        ),
        (
            "acme",
            "LEGAL-9",
            2,
            "legal",
            "Duplicate renewal legal note",
            "Duplicate renewal contract evidence restricted to the legal group.",
        ),
        (
            "other-co",
            "OTHER-1",
            1,
            "billing",
            "Other company policy",
            "Private policy from another tenant.",
        ),
        (
            "other-co",
            "OTHER-1",
            2,
            "billing",
            "Duplicate renewal private policy",
            "Duplicate renewal policy from another tenant.",
        ),
    ]
    with psycopg.connect(settings.dsn("admin")) as conn:
        for row in docs:
            conn.execute(
                "INSERT INTO app.knowledge(tenant_id,doc_id,version,access_group,title,body) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                row,
            )
        conn.execute(
            "UPDATE app.knowledge SET valid_until=now()-interval '1 day' WHERE doc_id='BILLING-7' AND version=2 AND valid_until IS NULL"
        )
