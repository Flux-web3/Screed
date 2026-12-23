"""The backup role can read everything and change nothing (docs/SECURITY.md).

Two attackers are tried against real PostgreSQL with the statements the owner runs:
the tool's own session, and somebody who stole the password and first switches the
role's read-only default off. The second one can still do four things PostgreSQL gives
every role; none touches SCREED's data, and the next backup refuses to run after them.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from test_backup_postgres import ROLE, source  # noqa: F401 - fixture

from screed_api import backup_drill, recovery
from screed_api.db.roles import backup_statements

pytestmark = pytest.mark.postgres

FORBIDDEN, READ_ONLY = "42501", "25006"  # insufficient_privilege, read_only_sql_transaction

#: Everything that would outlive the session, by kind. {owner_lob} exists already.
CHANGES = {
    "insert": "INSERT INTO worker_heartbeats (worker_id, started_at, last_seen_at)"
    " VALUES ('intruder', now(), now())",
    "update": "UPDATE jobs SET title = 'x'",
    "delete": "DELETE FROM jobs",
    "truncate": "TRUNCATE jobs CASCADE",
    "merge": "MERGE INTO jobs j USING (SELECT 1) s ON true WHEN MATCHED THEN DELETE",
    "copy in": "COPY worker_heartbeats FROM STDIN",
    "lock rows": "SELECT id FROM jobs LIMIT 1 FOR UPDATE",
    "lock table": "LOCK TABLE jobs IN ACCESS EXCLUSIVE MODE",
    "create table": "CREATE TABLE intruder (id int)",
    "create temporary table": "CREATE TEMPORARY TABLE intruder (id int)",
    "create sequence": "CREATE SEQUENCE intruder",
    "create view": "CREATE VIEW intruder AS SELECT 1",
    "create function": "CREATE FUNCTION intruder() RETURNS int LANGUAGE sql AS 'SELECT 1'",
    "create schema": "CREATE SCHEMA intruder",
    "create extension": "CREATE EXTENSION hstore",
    "create type": "CREATE TYPE intruder AS ENUM ('a')",
    "create index": "CREATE INDEX intruder ON jobs (id)",
    "create trigger": "CREATE TRIGGER intruder BEFORE INSERT ON jobs FOR EACH ROW"
    " EXECUTE FUNCTION suppress_redundant_updates_trigger()",
    "alter table": "ALTER TABLE jobs ADD COLUMN intruder int",
    "drop table": "DROP TABLE jobs CASCADE",
    "comment": "COMMENT ON TABLE jobs IS 'x'",
    "refresh statistics": "ALTER TABLE jobs ALTER COLUMN id SET STATISTICS 1",
    "drop schema": "DROP SCHEMA public CASCADE",
    "nextval": "SELECT nextval('{sequence}')",
    "setval": "SELECT setval('{sequence}', 1)",
    "alter sequence": "ALTER SEQUENCE {sequence} RESTART",
    "overwrite a large object": "SELECT lo_put({lob}, 0, 'x')",
    "open a large object for writing": "SELECT lo_open({lob}, 131072)",
    "delete a large object": "SELECT lo_unlink({lob})",
    "grant": "GRANT INSERT ON jobs TO PUBLIC",
    "create role": "CREATE ROLE intruder",
    "become the owner": "SET ROLE {owner}",
    "alter database": "ALTER DATABASE {database} SET work_mem = '1GB'",
    "create database": "CREATE DATABASE intruder",
    "alter system": "ALTER SYSTEM SET work_mem = '1GB'",
    "replication slot": "SELECT pg_create_physical_replication_slot('intruder')",
    "publication": "CREATE PUBLICATION intruder",
    "server file": "COPY jobs TO '/tmp/intruder'",
}

#: PostgreSQL's gifts to every role. They need the read-only default switched off, reach
#: only things the role itself owns, and no owner can take them away on Neon.
OWN_THINGS = {
    "a new large object": "SELECT lo_create(0)",
    "its own default privileges": "ALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO PUBLIC",
    "its own settings": "ALTER ROLE CURRENT_USER SET default_transaction_read_only = off",
    "its own password": "ALTER ROLE CURRENT_USER PASSWORD 'backup-test-only'",
}


@pytest.fixture()
def names(pg_engine: Engine) -> Iterator[dict[str, str]]:
    with pg_engine.begin() as connection:
        lob = connection.scalar(text("SELECT lo_from_bytea(0, 'owner''s')"))
        names = {
            "lob": str(lob),
            "sequence": connection.scalar(
                text("SELECT min(oid::regclass::text) FROM pg_class WHERE relkind = 'S'")
            ),
            "owner": f'"{connection.scalar(text("SELECT current_user"))}"',
            "database": f'"{pg_engine.url.database}"',
        }
    yield names
    with pg_engine.begin() as connection:
        connection.execute(text("SELECT lo_unlink(oid) FROM pg_largeobject_metadata"))


def state(pg_engine: Engine, names: dict[str, str]) -> dict:
    """Everything the attempts aim at: rows, structure, sequences, large objects, roles."""
    found = recovery.fingerprint(pg_engine.url.render_as_string(hide_password=False))
    queries = {
        "sequence": f"SELECT last_value::text || is_called::text FROM {names['sequence']}",
        "large objects": "SELECT string_agg(loid::text || encode(data, 'hex'), ',' ORDER BY loid)"
        " FROM pg_largeobject",
        **{
            name: f"SELECT md5(string_agg(x::text, ',' ORDER BY x::text)) FROM {name} x"
            for name in (
                "pg_class",
                "pg_attribute",
                "pg_proc",
                "pg_namespace",
                "pg_trigger",
                "pg_authid",
                "pg_auth_members",
                "pg_db_role_setting",
                "pg_default_acl",
                "pg_description",
                "pg_extension",
                "pg_replication_slots",
                "pg_publication",
                "pg_largeobject_metadata",
            )
        },
    }
    # Background vacuum may touch these columns at any time; no role can set them.
    queries["pg_class"] = queries["pg_class"].replace(
        "pg_class x",
        "(SELECT oid, relname, relowner, relacl, relkind, relnatts, relhasindex, relhastriggers,"
        " reloptions FROM pg_class WHERE relname NOT LIKE 'pg_t%') x",
    )
    with pg_engine.connect() as connection:
        return {**found, **{k: connection.scalar(text(q)) for k, q in queries.items()}}


def attempt(engine: Engine, statement: str) -> str | None:
    """The SQLSTATE a statement fails with, committed if it does not."""
    alone = statement.startswith(("ALTER SYSTEM", "CREATE DATABASE"))  # not in a transaction
    engine = engine.execution_options(isolation_level="AUTOCOMMIT") if alone else engine
    try:
        with engine.begin() as connection:
            if statement.startswith("COPY") and "STDIN" in statement:
                with connection.connection.driver_connection.cursor().copy(statement) as copy:
                    copy.write_row(["intruder"])
            else:
                connection.exec_driver_sql(statement)
    except DBAPIError as error:
        return error.orig.sqlstate
    except Exception as error:  # noqa: BLE001 - psycopg's own, from COPY
        return getattr(error, "sqlstate", None) or repr(error)
    return None


def thief(url: str) -> Engine:
    """The stolen password, with the role's read-only default switched off."""
    return create_engine(url, connect_args={"options": "-c default_transaction_read_only=off"})


def test_no_statement_changes_anything_the_role_does_not_own(
    source,  # noqa: F811
    pg_engine,
    names,
) -> None:
    before = state(pg_engine, names)
    tool, stolen = create_engine(source), thief(source)
    with stolen.connect() as connection:
        assert connection.scalar(text("SHOW transaction_read_only")) == "off"
        assert connection.scalar(text("SELECT count(*) FROM jobs")) > 0  # it does read
    allowed = {}
    for what, statement in CHANGES.items():
        sql = statement.format(**names)
        if (code := attempt(tool, sql)) not in (FORBIDDEN, READ_ONLY):
            allowed[f"{what}, as the tool"] = code
        if (code := attempt(stolen, sql)) != FORBIDDEN:
            allowed[f"{what}, with a stolen password"] = code
    tool.dispose()
    stolen.dispose()
    # PostgreSQL answers a grant one may not give with a warning, and grants nothing.
    assert allowed == {"grant, with a stolen password": None}
    assert state(pg_engine, names) == before


def test_the_tools_session_cannot_even_change_the_roles_own_things(source) -> None:  # noqa: F811
    engine = create_engine(source)
    codes = {what: attempt(engine, statement) for what, statement in OWN_THINGS.items()}
    engine.dispose()
    assert codes == dict.fromkeys(OWN_THINGS, READ_ONLY)


@pytest.mark.parametrize(
    ("what", "refused"),
    [
        ("a new large object", "owns a database object"),
        ("its own default privileges", "owns a database object"),
        ("its own settings", "not read-only by default"),
        ("its own password", None),  # locks the backup out, which the heartbeat reports
    ],
)
def test_what_a_thief_can_change_is_noticed_by_the_next_backup(
    source,  # noqa: F811
    pg_engine,
    what,
    refused,
) -> None:
    engine = thief(source)
    try:
        assert attempt(engine, OWN_THINGS[what]) is None  # PostgreSQL allows it
        if refused is None:
            backup_drill.require_safe_source(source)
            return
        with pytest.raises(backup_drill.DrillError, match=refused):
            backup_drill.require_safe_source(source)
    finally:
        engine.dispose()
        with pg_engine.begin() as connection:
            connection.execute(text("SELECT lo_unlink(oid) FROM pg_largeobject_metadata"))


#: One stray privilege each, given by the owner; {role} is the backup role.
STRAY = {
    "GRANT INSERT ON saved_jobs TO {role}": "change a table",
    "GRANT TRUNCATE ON saved_jobs TO {role}": "change a table",
    "GRANT TRIGGER ON saved_jobs TO {role}": "change a table",
    "GRANT UPDATE (title) ON jobs TO {role}": "change a table",
    "GRANT DELETE ON saved_jobs TO PUBLIC": "change a table",
    "GRANT USAGE ON SEQUENCE {sequence} TO {role}": "change a sequence",
    "GRANT UPDATE ON SEQUENCE {sequence} TO PUBLIC": "change a sequence",
    "GRANT CREATE ON SCHEMA public TO {role}": "create objects in a schema",
    "GRANT CREATE ON DATABASE {database} TO {role}": "create schemas or extensions",
    "GRANT TEMPORARY ON DATABASE {database} TO PUBLIC": "create temporary tables",
    "GRANT pg_write_all_data TO {role}": "member of another role",
    "GRANT pg_signal_backend TO {role} WITH INHERIT FALSE": "member of another role",
    "ALTER ROLE {role} CREATEDB": "administrative attribute",
    "ALTER ROLE {role} REPLICATION": "administrative attribute",
    "ALTER ROLE {role} BYPASSRLS": "administrative attribute",
    "GRANT ALTER SYSTEM ON PARAMETER work_mem TO {role}": "server setting",
    "ALTER ROLE {role} RESET ALL": "not read-only by default",
    "CREATE FUNCTION stray() RETURNS int LANGUAGE sql SECURITY DEFINER AS 'SELECT 1'": (
        "owner's rights"
    ),
}
UNDO = [
    "REVOKE ALL ON saved_jobs FROM PUBLIC",
    "REVOKE ALL ON SEQUENCE {sequence} FROM PUBLIC",
    "REVOKE pg_write_all_data, pg_signal_backend FROM {role}",
    "ALTER ROLE {role} NOCREATEDB NOREPLICATION NOBYPASSRLS",
    "REVOKE ALL ON PARAMETER work_mem FROM {role}",
    "DROP FUNCTION IF EXISTS stray()",
]


def test_every_stray_privilege_is_refused_and_the_grants_repair_what_they_can(
    source,  # noqa: F811
    pg_engine,
    names,
) -> None:
    with pg_engine.begin() as connection:
        connection.execute(text("SELECT lo_unlink(oid) FROM pg_largeobject_metadata"))
    backup_drill.require_safe_source(source)  # exactly the documented grants: accepted
    names = {**names, "role": ROLE}
    repair = backup_statements(
        ROLE, names["owner"].strip('"'), database=pg_engine.url.database, app_role=None
    )

    def run(statements: list[str]) -> None:
        with pg_engine.begin() as connection:
            for statement in statements:
                connection.exec_driver_sql(statement.format(**names))

    missed = {}
    for grant, reason in STRAY.items():
        run([grant])
        try:
            backup_drill.require_safe_source(source)
            missed[grant] = "accepted"
        except backup_drill.DrillError as error:
            if reason not in str(error):
                missed[grant] = str(error)
        finally:
            run(UNDO)
            run(repair)
        backup_drill.require_safe_source(source)
    assert missed == {}


def test_contents_the_checks_do_not_cover_are_refused(source, pg_engine, names) -> None:  # noqa: F811
    with pytest.raises(backup_drill.DrillError, match="large objects"):
        backup_drill.require_safe_source(source)
    with pg_engine.begin() as connection:
        connection.execute(text("SELECT lo_unlink(oid) FROM pg_largeobject_metadata"))
        connection.execute(text("CREATE SCHEMA elsewhere CREATE TABLE t (id int)"))
    try:
        with pytest.raises(backup_drill.DrillError, match="outside the public schema"):
            backup_drill.require_safe_source(source)
    finally:
        with pg_engine.begin() as connection:
            connection.execute(text("DROP SCHEMA elsewhere CASCADE"))


def test_the_grants_leave_the_application_role_as_it_was(source, pg_engine) -> None:  # noqa: F811
    """PUBLIC loses temporary tables; the application's role keeps them by name."""
    app = f"{ROLE}_app"
    check = text("SELECT has_database_privilege(:r, current_database(), 'TEMPORARY')")
    with pg_engine.begin() as connection:
        connection.execute(text(f"CREATE ROLE {app}"))
        owner = connection.scalar(text("SELECT current_user"))
        try:
            for statement in backup_statements(
                ROLE, owner, database=make_url(source).database, app_role=app
            ):
                connection.execute(text(statement))
            assert connection.scalar(check, {"r": app}) is True
            assert connection.scalar(check, {"r": ROLE}) is False
        finally:
            connection.execute(text(f"DROP OWNED BY {app}"))
            connection.execute(text(f"DROP ROLE {app}"))
