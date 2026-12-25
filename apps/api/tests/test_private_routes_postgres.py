"""Every private route, taken from the API's own description, so a new one is covered the
day it is added: without signing in it answers 401, and with another user's ids 404 and
nothing changes. All data is synthetic; Telegram is a fake.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from test_applications_postgres import APPS, AppEnv, env, iso

pytestmark = pytest.mark.postgres
__all__ = ["env"]

ME = "/v1/me"
Operation = tuple[str, str, dict[str, Any]]
#: Ids of public jobs, and names of a profile section: not someone's property.
NOT_OWNED = {"job_id", "kind", "position"}
#: The same fixed text for everyone.
PUBLIC = {f"{ME}/prep/rubric"}
#: Bodies the description alone does not make valid.
BODIES: dict[tuple[str, str], Any] = {
    ("POST", "/applications/{application_id}/activity"): {"kind": "call"},
    ("POST", "/applications/{application_id}/contacts"): {"name": "Someone"},
    ("POST", "/applications/{application_id}/follow-up"): {"outcome": "sent", "unplanned": True},
    ("PUT", "/applications/{application_id}/interviews/{interview_id}/review"): {"went_well": "x"},
    ("PUT", "/profile/{kind}/{record_id}"): {"language": "French"},
}


def operations(env: AppEnv, prefix: str) -> Iterator[Operation]:
    schema = env.client.get("/openapi.json").json()
    for path, methods in schema["paths"].items():
        for method, operation in methods.items():
            if path.startswith(prefix):
                yield method.upper(), path, operation


def sample(schema: dict[str, Any], node: dict[str, Any], name: str, env: AppEnv) -> Any:
    """The smallest value the description allows."""
    if "$ref" in node:
        node = schema["components"]["schemas"][node["$ref"].rsplit("/", 1)[1]]
    if "anyOf" in node:
        return sample(schema, node["anyOf"][0], name, env)
    if "enum" in node:
        return node["enum"][0]
    if "const" in node:
        return node["const"]
    kind = node.get("type")
    if kind == "object":
        wanted = node.get("required", [])
        return {k: sample(schema, node["properties"][k], k, env) for k in wanted}
    if kind == "array":
        return [sample(schema, node["items"], name, env)] * node.get("minItems", 0)
    if kind in ("integer", "number"):
        return node.get("minimum", 1)
    if kind == "boolean":
        return True
    formats = {
        "uuid": str(uuid4()),
        "date": env.clock().date().isoformat(),
        "date-time": iso(env.clock() + timedelta(days=1)),
    }
    return formats.get(node.get("format", ""), "x" * max(4, node.get("minLength", 4)))


def body_for(env: AppEnv, schema: dict[str, Any], op: Operation) -> Any:
    method, path, described = op
    if (method, path.removeprefix(ME)) in BODIES:
        return BODIES[method, path.removeprefix(ME)]
    content = described.get("requestBody", {}).get("content", {}).get("application/json")
    return sample(schema, content["schema"], "", env) if content else None


def belongings(env: AppEnv, who: dict[str, str]) -> dict[str, str]:
    """One of everything a path can name, owned by ``who``."""

    def made(method: str, path: str, **body: Any) -> dict[str, Any]:
        response = env.client.request(method, ME + path, headers=who, json=body or None)
        assert response.status_code in (200, 201), (path, response.text)
        return dict(response.json())

    soon = iso(env.clock() + timedelta(days=2))
    app = env.manual(who, "Acme", "Engineer")
    base = f"/applications/{app['id']}"
    made("POST", f"{base}/interviews", scheduled_at=soon)
    made("POST", f"{base}/contacts", name="Someone")
    made("POST", f"{base}/reminders", remind_at=soon, note="Call them")
    made("PUT", f"{base}/offer", received_on=env.clock().date().isoformat())
    app = env.client.get(f"{APPS}/{app['id']}", headers=who).json()
    capture = made("POST", "/captures", text="Data Engineer at Example Ltd. Apply by email.")
    plan = made("POST", "/prep/plans", application_id=app["id"])
    note = made("POST", f"/prep/plans/{plan['id']}/notes", kind="talking_point", text="Mention it")
    answer = made("POST", "/prep/answers", title="Mine")
    practice = made("POST", "/prep/practice", plan_id=plan["id"])
    document = made("POST", "/documents", kind="cover_letter", application_id=app["id"])
    search = made("POST", "/saved-searches", name="Mine", query={"q": "engineer"})
    preference = made("POST", "/preferences", name="Mine")
    skill = made("POST", "/profile/skills", name="Python")
    language = made("POST", "/profile/languages", language="French")
    session = env.client.get(f"{ME}/sessions", headers=who).json()[0]
    return {
        "application_id": app["id"],
        "interview_id": app["interviews"][0]["id"],
        "contact_id": app["contacts"][0]["id"],
        "reminder_id": app["reminders"][0]["id"],
        "event_id": app["events"][0]["id"],
        "capture_id": capture["id"],
        "plan_id": plan["id"],
        "task_id": plan["tasks"][0]["id"],
        "question_id": plan["questions"][0]["id"],
        "note_id": note["id"],
        "answer_id": answer["id"],
        "session_id": practice["id"],
        "document_id": document["id"],
        "version_id": document["current"]["id"],
        "search_id": search["id"],
        "profile_id": preference["id"],
        "skill_id": skill["id"],
        "record_id": language["id"],
        "login_id": session["id"],
    }


def test_every_private_route_needs_a_session(env: AppEnv) -> None:
    checked = 0
    for method, path, _ in [*operations(env, ME), *operations(env, "/v1/admin")]:
        if path in PUBLIC:
            continue
        real = re.sub(r"\{(\w+)\}", lambda _: str(uuid4()), path)
        response = env.client.request(method, real)
        assert response.status_code in (401, 403, 404), (method, path, response.status_code)
        if path.startswith(ME):
            assert response.status_code == 401, (method, path, response.status_code)
        checked += 1
    assert checked > 150


def test_no_private_route_reaches_another_users_records(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    ids = belongings(env, ada)
    before = env.client.get(f"{ME}/export", headers=ada).json()
    schema = env.client.get("/openapi.json").json()
    names: set[str] = set()
    wrong = []
    for op in operations(env, ME):
        method, path, _ = op
        owned = set(re.findall(r"\{(\w+)\}", path)) - NOT_OWNED
        if not owned:
            continue
        values = ids | {"job_id": str(env.jobs(1)[0]), "kind": "resume", "position": "0"}
        if path.startswith(f"{ME}/sessions/"):
            values["session_id"] = ids["login_id"]
        if path.startswith(f"{ME}/profile/"):
            values["kind"] = "languages"
        names |= owned
        real = path.format_map({**{n: str(uuid4()) for n in owned}, **values})
        if path.endswith("/adapt"):
            real += f"?plan_id={ids['plan_id']}"
        body = body_for(env, schema, op)
        response = env.client.request(method, real, headers=bob, json=body)
        if response.status_code != 404:
            wrong.append((method, path, response.status_code, response.text[:200]))
    assert not wrong, "\n".join(map(str, wrong))
    after = env.client.get(f"{ME}/export", headers=ada).json()
    for export in (before, after):
        export.pop("exported_at", None)
    assert after == before
    # A path parameter nothing was made for would only prove that a random id is unknown.
    assert names - set(ids) <= {"resume_id", "item_id", "notification_id"}
