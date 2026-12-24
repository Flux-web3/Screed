"""The backup role cannot change SCREED's data (docs/SECURITY.md, "The backup role").

Two attackers are tried against real PostgreSQL with the statements the owner runs:
the tool's own session, and somebody who stole the password and first switches the
role's read-only default off. The second one can still do four things PostgreSQL gives
every role, so the role is not strictly read-only. None touches SCREED's data, and the
next backup refuses to run after them. The clean-up in docs/RECOVERY.md is run as written.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from test_backup_postgres import ROLE, source  # noqa: F401 - fixture
from test_release_postgres import health

from screed_api import backup_drill, recovery
from screed_api.db.roles import BACKUP_CONNECTIONS, backup_statements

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
    "own a table": "ALTER TABLE jobs OWNER TO {role}",
    "own a sequence": "ALTER SEQUENCE {sequence} OWNER TO {role}",
    "own the schema": "ALTER SCHEMA public OWNER TO {role}",
    "own the database": "ALTER DATABASE {database} OWNER TO {role}",
    "own a large object": "ALTER LARGE OBJECT {lob} OWNER TO {role}",
    "own everything": "REASSIGN OWNED BY {owner} TO {role}",
    "join the owner": "GRANT {owner} TO {role}",
    "join a writing role": "GRANT pg_write_all_data TO {role}",
    "open its data to others": "GRANT {role} TO pg_monitor",
    "owner's default privileges": "ALTER DEFAULT PRIVILEGES FOR ROLE {owner}"
    " GRANT ALL ON TABLES TO {role}",
    "owner's password": "ALTER ROLE {owner} PASSWORD 'x'",
    "its own attributes": "ALTER ROLE {role} CREATEROLE",
    "its own connection limit": "ALTER ROLE {role} CONNECTION LIMIT 100",
    "its own expiry": "ALTER ROLE {role} VALID UNTIL 'infinity'",
    "rename the owner": "ALTER ROLE {owner} RENAME TO intruder",
    "event trigger": "CREATE EVENT TRIGGER intruder ON ddl_command_start"
    " EXECUTE FUNCTION suppress_redundant_updates_trigger()",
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
            "role": ROLE,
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


def test_what_is_hidden_in_another_database_is_noticed(
    source,  # noqa: F811
    pg_engine,
    pg_session_factory,
) -> None:
    """Every login role may connect to ``postgres``, which a dump of SCREED never sees."""
    elsewhere = {"database": "postgres"}
    engine = thief(make_url(source).set(**elsewhere).render_as_string(hide_password=False))
    owner = create_engine(pg_engine.url.set(**elsewhere))
    try:
        assert "large_objects_found" not in health(pg_session_factory)["reasons"]
        assert attempt(engine, OWN_THINGS["a new large object"]) is None
        with pytest.raises(backup_drill.DrillError, match="owns a database object"):
            backup_drill.require_safe_source(source)
        assert "large_objects_found" in health(pg_session_factory)["reasons"]
    finally:
        engine.dispose()
        with owner.begin() as connection:
            connection.execute(text(f"DROP OWNED BY {ROLE}"))
        owner.dispose()


def test_the_grants_undo_settings_planted_for_one_database(source, pg_engine) -> None:  # noqa: F811
    engine = thief(source)
    planted = f'ALTER ROLE CURRENT_USER IN DATABASE "{pg_engine.url.database}" SET '
    assert attempt(engine, planted + "default_transaction_read_only = off") is None
    engine.dispose()
    with pytest.raises(backup_drill.DrillError, match="not read-only by default"):
        backup_drill.require_safe_source(source)
    with pg_engine.begin() as connection:
        me = connection.scalar(text("SELECT current_user"))
        for statement in backup_statements(
            ROLE, me, database=pg_engine.url.database, app_role=None
        ):
            connection.exec_driver_sql(statement)
        limit = text("SELECT rolconnlimit FROM pg_roles WHERE rolname = :r")
        assert connection.scalar(limit, {"r": ROLE}) == BACKUP_CONNECTIONS
    backup_drill.require_safe_source(source)


def runbook() -> list[list[str]]:
    """The SQL blocks of docs/RECOVERY.md, "The backup password was changed or stolen"."""
    page = (Path(__file__).parents[3] / "docs/RECOVERY.md").read_text(encoding="utf-8")
    section = page.split("### The backup password was changed or stolen")[1].split("\n### ")[0]
    blocks = re.findall(r"```sql\n(.*?)```", section, re.S)
    code = [re.sub(r"--.*", "", re.sub(r"^ +", "", b, flags=re.M)) for b in blocks]
    return [[s.strip() for s in b.split(";") if s.strip()] for b in code]


def test_the_owner_recovers_from_a_stolen_and_changed_password(pg_engine) -> None:
    """As on Neon: the owner is no superuser and got the role by creating it."""
    suffix = uuid4().hex[:8]
    owner, app, database = f"owner_{suffix}", f"app_{suffix}", f"rescue_{suffix}"
    admin = pg_engine.execution_options(isolation_level="AUTOCOMMIT")

    def url(role: str, password: str, name: str = database) -> str:
        changed = pg_engine.url.set(username=role, password=password, database=name)
        return changed.render_as_string(hide_password=False)

    def run(name: str, statements: list[str]) -> None:
        engine = create_engine(url(owner, "o", name), isolation_level="AUTOCOMMIT")
        try:
            with engine.connect() as connection:
                for statement in statements:
                    connection.exec_driver_sql(re.sub(r"\bscreed_backup\b", ROLE, statement))
        finally:
            engine.dispose()

    def stored() -> int:
        with create_engine(url(owner, "o")).connect() as connection:
            return connection.scalar(text("SELECT pg_total_relation_size('pg_largeobject')"))

    def create(password: str) -> str:
        run(database, [f"CREATE ROLE {ROLE} LOGIN PASSWORD '{password}'"])
        run(database, backup_statements(ROLE, owner, database=database, app_role=app))
        backup_drill.require_safe_source(url(ROLE, password))
        return url(ROLE, password)

    with admin.connect() as connection:
        connection.execute(text(f"CREATE ROLE {owner} LOGIN CREATEROLE PASSWORD 'o'"))
        connection.execute(text(f"CREATE ROLE {app} LOGIN PASSWORD 'a'"))
        connection.execute(text(f"CREATE DATABASE {database} OWNER {owner}"))
    held = None
    try:
        run(database, ["CREATE TABLE kept (id int)", "INSERT INTO kept VALUES (1)"])
        engine = thief(create("first"))
        fill = "SELECT lo_from_bytea(0, decode(string_agg(md5(g::text), ''), 'hex'))"
        assert attempt(engine, f"{fill} FROM generate_series(1, 262144) g") is None  # 4 MB
        assert stored() > 4 * 1024**2
        for what in ("its own default privileges", "its own settings", "its own password"):
            assert attempt(engine, OWN_THINGS[what]) is None
        there = thief(url(ROLE, "backup-test-only", "postgres"))
        assert attempt(there, OWN_THINGS["a new large object"]) is None
        there.dispose()
        held = engine.connect()  # a new password alone would leave this session open
        assert held.scalar(text("SELECT count(*) FROM kept")) == 1

        lock_out, remove, give_back = runbook()
        run(database, lock_out)
        with pytest.raises(DBAPIError):
            held.scalar(text("SELECT 1"))
        *look_and_drop, drop_role = remove
        run(database, look_and_drop)
        with pytest.raises(DBAPIError, match="in database postgres"):  # as the page says
            run(database, [drop_role])
        run("postgres", [s for s in look_and_drop if s.startswith("DROP OWNED")])
        run(database, [drop_role])
        run(database, give_back)
        assert stored() < 1024**2
        create("second")
        for old in ("first", "backup-test-only"):
            with pytest.raises(DBAPIError):
                create_engine(url(ROLE, old)).connect()
        run(database, ["DELETE FROM kept"])  # the owner's own rights are intact
    finally:
        if held is not None:
            held.invalidate()
        elsewhere = create_engine(pg_engine.url.set(database="postgres"))
        with elsewhere.begin() as connection:  # whatever a failed run left there
            if connection.scalar(text("SELECT to_regrole(:r)"), {"r": ROLE}):
                connection.execute(text(f"DROP OWNED BY {ROLE}"))
        elsewhere.dispose()
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE {database} WITH (FORCE)"))
            for role in (ROLE, app, owner):
                connection.execute(text(f"DROP ROLE IF EXISTS {role}"))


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
