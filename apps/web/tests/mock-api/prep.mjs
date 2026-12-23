// In-memory interview preparation for the mock API (synthetic data only).
// Questions are a small fixed rule set mirroring the API's shape, enough for
// browser tests to exercise plans, answers and practice.
import { candidateView } from "./candidate.mjs";
import * as F from "./fixtures.mjs";

let seq = 0;
const uuid = (p) => `00000000-0000-4000-${p}-${String(++seq).padStart(12, "0")}`;
const now = () => new Date().toISOString();

const RUBRIC = [
  ["relevance", "Relevance"],
  ["structure", "Structure"],
  ["specificity", "Specificity"],
  ["ownership", "Ownership"],
  ["outcome", "Outcome"],
].map(([key, label]) => ({
  key,
  label,
  question: `${label}?`,
  levels: ["Weak", "Partial", "Good", "Strong"],
}));

function state(u) {
  u.prep ??= { plans: [], answers: [], sessions: [] };
  return u.prep;
}

function progress(p, s) {
  return {
    tasks_done: p.tasks.filter((t) => t.done).length,
    tasks_total: p.tasks.length,
    questions: p.questions.length,
    answered: p.questions.filter((q) => q.answer_id).length,
    practice_sessions: s.sessions.filter((x) => x.plan_id === p.id).length,
  };
}

function planOut(u, p) {
  const s = state(u);
  const out = { ...p, progress: progress(p, s) };
  for (const key of ["tasks", "questions", "notes", "requirements", "entries"]) delete out[key];
  return out;
}

function listing(p) {
  const asks = [...p.requirements.skills, ...p.requirements.required];
  return asks.length
    ? {
        state: "current",
        message: "Based on the listing as saved with this plan.",
        checked_at: p.created_at,
      }
    : {
        state: "missing",
        message:
          "There is no job description to prepare from. Add what the employer asks for; until then, only general questions are shown.",
        checked_at: p.created_at,
      };
}

function fit(skills, p) {
  const items = [
    ...skills.map((s) => ({
      text: s.skill,
      importance: "listed",
      group: "skills",
      category: { confirmed: "supported", unconfirmed: "partial" }[s.status] ?? "not_found",
      detail: null,
      evidence: s.evidence,
    })),
    ...p.requirements.required.map((text) => ({
      text,
      importance: "required",
      group: "other",
      category: "undetermined",
      detail: null,
      evidence: [],
    })),
  ];
  return {
    document: null,
    items,
    strengths: items.filter((i) => i.category === "supported").length,
    gaps: items.filter((i) => ["partial", "not_found"].includes(i.category)).length,
    note: "“Not found” means your profile does not show it. It is not a judgement of you.",
  };
}

function offered(skills, p) {
  return [
    ...skills
      .filter((s) => s.status === "confirmed")
      .map((s) => ({
        kind: "talking_point",
        text: `Say where you used ${s.skill}.`,
        evidence: [{ kind: "skill", label: s.skill }],
      })),
    {
      kind: "ask",
      text: "What would you want the person in this role to achieve in the first three months?",
      evidence: [{ kind: "job", label: p.job_title }],
    },
  ].filter((s) => !p.entries.some((e) => e.kind === s.kind && e.text === s.text));
}

function detail(u, p) {
  const view = candidateView(u);
  const skills = p.requirements.skills.map((skill) => ({
    skill,
    status: view.status(skill) === "unconfirmed" ? "unconfirmed" : view.status(skill),
    evidence: [],
  }));
  return {
    ...planOut(u, p),
    notes: p.notes,
    requirements: p.requirements,
    skills,
    related_experience: view.experience
      .filter((e) => p.job_title.toLowerCase().includes(String(e.data.title).toLowerCase()))
      .map((e) => ({ id: e.id, title: e.data.title, company: e.data.company ?? null })),
    tasks: p.tasks,
    questions: p.questions,
    listing: listing(p),
    fit: fit(skills, p),
    entries: p.entries,
    suggestions: offered(skills, p),
    generator: "prep-rules-1",
    generator_note:
      "Questions are built by fixed rules from this listing and your own profile, not by AI. Each one shows why it was chosen and what it is based on.",
  };
}

function q(p, category, text, competency, rationale, evidence, rule) {
  return {
    id: uuid("9a01"),
    category,
    text,
    competency,
    rationale,
    evidence,
    source: "rules",
    rule,
    answer_id: null,
    _plan: p,
  };
}

function build(u, p) {
  const view = candidateView(u);
  const out = [];
  for (const skill of p.requirements.skills) {
    const st = view.status(skill);
    out.push(
      st === "confirmed"
        ? q(
            p,
            "technical",
            `Walk me through a piece of work where you used ${skill}.`,
            skill,
            `The listing asks for ${skill}, and you confirmed it.`,
            [{ kind: "job_skill", label: skill }],
            "technical:confirmed_skill",
          )
        : q(
            p,
            "technical",
            `This role uses ${skill}. How would you get up to speed with it?`,
            skill,
            `The listing asks for ${skill}, which your profile does not show. This is not a judgement of your suitability.`,
            [{ kind: "job_skill", label: skill }],
            "technical:missing_skill",
          ),
    );
  }
  for (const e of view.experience.slice(0, 2))
    out.push(
      q(
        p,
        "experience",
        `What did you achieve as ${e.data.title}?`,
        "Impact and ownership",
        "This role is in your profile.",
        [{ kind: "experience", id: e.id, label: e.data.title }],
        "experience:role",
      ),
    );
  out.push(
    q(
      p,
      "behavioural",
      "Tell me about a mistake you made at work. What did you learn?",
      "Learning from mistakes",
      "A common interview question for most roles; not specific to this listing.",
      [],
      "core:learning_from_mistakes",
    ),
  );
  out.push(
    q(
      p,
      "collaboration",
      "Describe a disagreement with a colleague. How did you handle it?",
      "Resolving disagreement",
      "A common interview question for most roles; not specific to this listing.",
      [],
      "core:resolving_disagreement",
    ),
  );
  out.push(
    q(
      p,
      "situational",
      "You are given a task with unclear requirements and a near deadline. What do you do?",
      "Handling ambiguity",
      "A common interview question for most roles; not specific to this listing.",
      [],
      "core:handling_ambiguity",
    ),
  );
  out.push(
    q(
      p,
      "experience",
      `Why are you interested in this ${p.job_title} role?`,
      "Motivation",
      "Asked in almost every interview.",
      [{ kind: "job", label: p.job_title }],
      "experience:motivation",
    ),
  );
  for (const item of out) delete item._plan;
  return out;
}

function feedback(a) {
  const words = (t) => (t ?? "").split(/\s+/).filter(Boolean).length;
  const missing = ["situation", "task", "action", "result"].filter((k) => words(a[k]) < 3);
  const notes = [
    missing.length
      ? {
          criterion: "structure",
          status: "improve",
          message: `Still to write: ${missing.join(", ")}. Drafts can be saved as they are.`,
          source: "rules",
        }
      : {
          criterion: "structure",
          status: "good",
          message: "All four STAR parts are written.",
          source: "rules",
        },
  ];
  if (/\bwe\b/i.test(a.action ?? "") && !/\bI\b/.test(a.action ?? ""))
    notes.push({
      criterion: "ownership",
      status: "improve",
      message: "The action mostly says “we”. Say which steps you took.",
      source: "rules",
    });
  notes.push(
    a.links?.length
      ? {
          criterion: "evidence",
          status: "good",
          message: `Linked to ${a.links.length} item(s) in your profile.`,
          source: "rules",
        }
      : {
          criterion: "evidence",
          status: "improve",
          message: "Link the role, project or skill this example comes from.",
          source: "rules",
        },
  );
  return notes;
}

function answerOut(a) {
  return { ...a, feedback: feedback(a) };
}

function linkLabel(u, link) {
  const view = candidateView(u);
  if (link.kind === "skill") return view.skills.find((s) => s.id === link.id)?.name;
  const list = link.kind === "experience" ? view.experience : view.projects;
  const r = list.find((x) => x.id === link.id);
  if (!r) return undefined;
  return link.kind === "experience"
    ? r.data.title + (r.data.company ? ` at ${r.data.company}` : "")
    : r.data.name;
}

function sessionOut(s) {
  const answered = s.responses.filter((r) => r.response && r.response.trim()).length;
  const { responses, ...rest } = s;
  return { ...rest, answered, total: responses.length };
}

function sessionDetail(s) {
  const rated = {};
  for (const r of s.responses)
    for (const [k, v] of Object.entries(r.self_scores)) (rated[k] ??= []).push(v);
  const self_assessment = Object.entries(rated)
    .map(([k, vals]) => ({
      criterion: k,
      label: RUBRIC.find((c) => c.key === k).label,
      average: Math.round((vals.reduce((a, b) => a + b, 0) / vals.length) * 100) / 100,
      rated: vals.length,
    }))
    .sort((a, b) => a.average - b.average);
  const out = sessionOut(s);
  return {
    ...out,
    responses: s.responses,
    summary: { answered: out.answered, total: out.total, self_assessment, coaching_counts: {} },
    rubric: RUBRIC,
  };
}

export function handlePrep(u, method, path, url, body, send, error) {
  if (!path.startsWith("/v1/me/prep")) return false;
  const s = state(u);
  const plan = (id) => s.plans.find((p) => p.id === id);
  let m;
  if (path === "/v1/me/prep" && method === "GET") {
    const apps = u.applications ?? [];
    const upcoming = apps.flatMap((a) =>
      (a.interviews ?? [])
        .filter((i) => i.status === "scheduled" && i.scheduled_at > now())
        .map((i) => {
          const p = s.plans.find(
            (x) => x.status === "active" && (x.interview?.id === i.id || x.application_id === a.id),
          );
          return {
            interview_id: i.id,
            application_id: a.id,
            job_title: a.job_title,
            company_name: a.company_name,
            scheduled_at: i.scheduled_at,
            kind: i.kind,
            plan_id: p?.id ?? null,
            progress: p ? progress(p, s) : null,
          };
        }),
    );
    return send(200, {
      plans: s.plans.filter((p) => p.status === "active").map((p) => planOut(u, p)),
      upcoming,
      answers: s.answers.length,
      practice_sessions: s.sessions.length,
    });
  }
  if (path === "/v1/me/prep/plans" && method === "GET") {
    const appId = url.searchParams.get("application_id");
    return send(
      200,
      s.plans.filter((p) => !appId || p.application_id === appId).map((p) => planOut(u, p)),
    );
  }
  if (path === "/v1/me/prep/plans" && method === "POST") {
    let app = null;
    let interview = null;
    if (body.interview_id) {
      for (const a of u.applications ?? [])
        for (const i of a.interviews ?? [])
          if (i.id === body.interview_id) [app, interview] = [a, i];
      if (!interview) return error(404, "Interview not found");
    } else if (body.application_id) {
      app = (u.applications ?? []).find((a) => a.id === body.application_id);
      if (!app) return error(404, "Application not found");
      interview = (app.interviews ?? []).find((i) => i.status === "scheduled") ?? null;
    }
    const found = F.JOBS.find((j) => j.id === (body.job_id ?? app?.job_id));
    const job = found ? F.detail(found) : null;
    if (!job && !app)
      return send(422, {
        detail: "Choose a job or an application to prepare for.",
        code: "target_required",
      });
    const title = app?.job_title ?? job.title;
    const company = app?.company_name ?? job?.company?.name ?? null;
    const p = {
      id: uuid("9a00"),
      title: `${title}${company ? ` · ${company}` : ""}`,
      job_id: job?.id ?? null,
      application_id: app?.id ?? null,
      interview: interview
        ? {
            id: interview.id,
            scheduled_at: interview.scheduled_at,
            kind: interview.kind,
            status: interview.status,
          }
        : null,
      job_title: title,
      company_name: company,
      status: "active",
      profile_version: u.profile.version ?? 1,
      resume_document_id: null,
      notes: null,
      requirements: {
        responsibilities: job?.responsibilities ?? [],
        required: job?.required_qualifications ?? [],
        preferred: [],
        skills: job?.skills ?? [],
        captured_at: now(),
      },
      tasks: [],
      questions: [],
      created_at: now(),
      updated_at: now(),
    };
    const labels = [
      "Re-read the listing and note the three requirements you match best",
      "Draft STAR answers for at least three questions",
      "Complete a practice session",
      "Prepare two or three questions to ask the interviewer",
    ];
    if (interview) labels.push("Confirm the interview time, format and location or link");
    p.entries = [];
    p.tasks = labels.map((label, i) => ({
      id: uuid("9a02"),
      label,
      priority: i === 0 ? "high" : "normal",
      done: false,
      source: "suggested",
    }));
    p.questions = build(u, p);
    s.plans.unshift(p);
    return send(201, detail(u, p));
  }
  if ((m = path.match(/^\/v1\/me\/prep\/plans\/([\w-]+)$/))) {
    const p = plan(m[1]);
    if (!p) return error(404, "Plan not found");
    if (method === "GET") return send(200, detail(u, p));
    if (method === "PATCH") {
      Object.assign(p, body, { updated_at: now() });
      return send(200, detail(u, p));
    }
    if (method === "DELETE") {
      s.plans = s.plans.filter((x) => x !== p);
      for (const x of s.sessions) if (x.plan_id === p.id) x.plan_id = null;
      return send(204, null);
    }
  }
  if ((m = path.match(/^\/v1\/me\/prep\/plans\/([\w-]+)\/refresh$/)) && method === "POST") {
    const p = plan(m[1]);
    if (!p) return error(404, "Plan not found");
    const kept = p.questions.filter((x) => x.source === "user" || x.answer_id);
    const keys = new Set(kept.map((x) => x.text));
    p.questions = [...kept, ...build(u, p).filter((x) => !keys.has(x.text))];
    p.profile_version = u.profile.version ?? 1;
    return send(200, detail(u, p));
  }
  if ((m = path.match(/^\/v1\/me\/prep\/plans\/([\w-]+)\/notes(?:\/([\w-]+))?$/))) {
    const p = plan(m[1]);
    const note = p?.entries.find((x) => x.id === m[2]);
    if (!p || (m[2] && !note)) return error(404, "Note not found");
    const needsSource = (n) => n.kind === "research" && !n.source_name && !n.source_url;
    if (method === "DELETE") {
      p.entries = p.entries.filter((x) => x !== note);
      return send(204, null);
    }
    const next = {
      ...(note ?? {
        id: uuid("9a05"),
        source_name: null,
        source_url: null,
        found_on: null,
        source: "user",
        evidence: [],
        created_at: now(),
      }),
      ...body,
      updated_at: now(),
    };
    if (needsSource(next))
      return send(422, {
        detail: "Say where you found it: a link or a name.",
        code: "source_required",
      });
    if (note) Object.assign(note, next);
    else p.entries.push(next);
    return send(note ? 200 : 201, next);
  }
  if ((m = path.match(/^\/v1\/me\/prep\/plans\/([\w-]+)\/tasks$/)) && method === "POST") {
    const p = plan(m[1]);
    if (!p) return error(404, "Plan not found");
    if (!body.label?.trim()) return send(422, { detail: "Label is required" });
    const t = {
      id: uuid("9a02"),
      label: body.label.trim(),
      priority: body.priority ?? "normal",
      done: false,
      source: "user",
    };
    p.tasks.push(t);
    return send(201, t);
  }
  if ((m = path.match(/^\/v1\/me\/prep\/plans\/([\w-]+)\/tasks\/([\w-]+)$/))) {
    const p = plan(m[1]);
    const t = p?.tasks.find((x) => x.id === m[2]);
    if (!t) return error(404, "Task not found");
    if (method === "PATCH") {
      Object.assign(t, body);
      return send(200, t);
    }
    if (method === "DELETE") {
      p.tasks = p.tasks.filter((x) => x !== t);
      return send(204, null);
    }
  }
  if ((m = path.match(/^\/v1\/me\/prep\/plans\/([\w-]+)\/questions$/)) && method === "POST") {
    const p = plan(m[1]);
    if (!p) return error(404, "Plan not found");
    const item = {
      id: uuid("9a01"),
      category: body.category,
      text: body.text,
      competency: body.competency || "Your own question",
      rationale: "Added by you.",
      evidence: [],
      source: "user",
      rule: null,
      answer_id: null,
    };
    p.questions.push(item);
    return send(201, item);
  }
  const findQuestion = (id) => {
    for (const p of s.plans) {
      const item = p.questions.find((x) => x.id === id);
      if (item) return [p, item];
    }
    return [null, null];
  };
  if ((m = path.match(/^\/v1\/me\/prep\/questions\/([\w-]+)$/)) && method === "DELETE") {
    const [p, item] = findQuestion(m[1]);
    if (!item) return error(404, "Question not found");
    p.questions = p.questions.filter((x) => x !== item);
    return send(204, null);
  }
  if ((m = path.match(/^\/v1\/me\/prep\/questions\/([\w-]+)\/answer$/)) && method === "PUT") {
    const [, item] = findQuestion(m[1]);
    if (!item) return error(404, "Question not found");
    if (body.answer_id && !s.answers.some((a) => a.id === body.answer_id))
      return error(404, "Answer not found");
    item.answer_id = body.answer_id ?? null;
    return send(200, item);
  }
  if (path === "/v1/me/prep/answers" && method === "GET") {
    const planId = url.searchParams.get("plan_id");
    return send(
      200,
      s.answers.filter((a) => !planId || !a.plan_id || a.plan_id === planId).map(answerOut),
    );
  }
  const withLabels = (links) =>
    (links ?? [])
      .map((l) => ({ kind: l.kind, id: l.id, label: linkLabel(u, l) }))
      .filter((l) => l.label);
  if (path === "/v1/me/prep/answers" && method === "POST") {
    if (!body.title?.trim()) return send(422, { detail: "Title is required" });
    const a = {
      id: uuid("9a03"),
      title: body.title,
      situation: body.situation ?? null,
      task: body.task ?? null,
      action: body.action ?? null,
      result: body.result ?? null,
      competencies: body.competencies ?? [],
      links: withLabels(body.links),
      plan_id: body.plan_id ?? null,
      base_answer_id: null,
      created_at: now(),
      updated_at: now(),
    };
    s.answers.unshift(a);
    return send(201, answerOut(a));
  }
  if ((m = path.match(/^\/v1\/me\/prep\/answers\/([\w-]+)$/))) {
    const a = s.answers.find((x) => x.id === m[1]);
    if (!a) return error(404, "Answer not found");
    if (method === "GET") return send(200, answerOut(a));
    if (method === "PATCH") {
      Object.assign(a, body, { updated_at: now() });
      if (body.links) a.links = withLabels(body.links);
      return send(200, answerOut(a));
    }
    if (method === "DELETE") {
      s.answers = s.answers.filter((x) => x !== a);
      for (const p of s.plans)
        for (const item of p.questions) if (item.answer_id === a.id) item.answer_id = null;
      return send(204, null);
    }
  }
  if ((m = path.match(/^\/v1\/me\/prep\/answers\/([\w-]+)\/adapt$/)) && method === "POST") {
    const a = s.answers.find((x) => x.id === m[1]);
    const p = plan(url.searchParams.get("plan_id"));
    if (!a || !p) return error(404, "Not found");
    const copy = {
      ...a,
      id: uuid("9a03"),
      title: `${a.title} (${p.job_title})`,
      plan_id: p.id,
      base_answer_id: a.id,
    };
    s.answers.unshift(copy);
    return send(201, answerOut(copy));
  }
  if (path === "/v1/me/prep/practice" && method === "GET")
    return send(200, s.sessions.map(sessionOut));
  if (path === "/v1/me/prep/practice" && method === "POST") {
    const p = body.plan_id ? plan(body.plan_id) : null;
    if (body.plan_id && !p) return error(404, "Plan not found");
    const category = body.category ?? "mixed";
    let pool = p
      ? p.questions
      : [
          {
            id: null,
            text: "Tell me about a mistake you made at work.",
            category: "behavioural",
            competency: "Learning from mistakes",
          },
          {
            id: null,
            text: "Describe a disagreement with a colleague.",
            category: "collaboration",
            competency: "Resolving disagreement",
          },
          {
            id: null,
            text: "You are given a task with unclear requirements.",
            category: "situational",
            competency: "Handling ambiguity",
          },
        ];
    if (category !== "mixed") pool = pool.filter((x) => x.category === category);
    pool = pool.slice(0, body.count ?? 5);
    if (!pool.length)
      return send(422, {
        detail: "No questions match that choice. Try a mixed session.",
        code: "no_questions",
      });
    const session = {
      id: uuid("9a04"),
      plan_id: p?.id ?? null,
      title: p?.title ?? "General practice",
      category,
      status: "in_progress",
      created_at: now(),
      completed_at: null,
      responses: pool.map((x, position) => ({
        position,
        question_id: x.id,
        question_text: x.text,
        category: x.category,
        competency: x.competency,
        response: null,
        self_scores: {},
        feedback: [],
        answered_at: null,
      })),
    };
    s.sessions.unshift(session);
    return send(201, sessionDetail(session));
  }
  if ((m = path.match(/^\/v1\/me\/prep\/practice\/([\w-]+)$/))) {
    const session = s.sessions.find((x) => x.id === m[1]);
    if (!session) return error(404, "Session not found");
    if (method === "GET") return send(200, sessionDetail(session));
    if (method === "DELETE") {
      s.sessions = s.sessions.filter((x) => x !== session);
      return send(204, null);
    }
  }
  if (
    (m = path.match(/^\/v1\/me\/prep\/practice\/([\w-]+)\/responses\/(\d+)$/)) &&
    method === "PUT"
  ) {
    const session = s.sessions.find((x) => x.id === m[1]);
    const r = session?.responses[Number(m[2])];
    if (!r) return error(404, "Not found");
    if (body.response !== undefined && body.response !== null) {
      r.response = body.response;
      r.answered_at = now();
      const words = body.response.split(/\s+/).filter(Boolean).length;
      r.feedback =
        words < 15
          ? [
              {
                criterion: "structure",
                status: "improve",
                message: "Short answer. Aim for the situation, what you did and the result.",
                source: "rules",
              },
            ]
          : [
              {
                criterion: "ownership",
                status: "good",
                message: "Your own actions are described in first person.",
                source: "rules",
              },
            ];
    }
    if (body.self_scores) r.self_scores = body.self_scores;
    return send(200, sessionDetail(session));
  }
  if ((m = path.match(/^\/v1\/me\/prep\/practice\/([\w-]+)\/complete$/)) && method === "POST") {
    const session = s.sessions.find((x) => x.id === m[1]);
    if (!session) return error(404, "Session not found");
    session.status = "completed";
    session.completed_at = now();
    return send(200, sessionDetail(session));
  }
  return error(404, "Not found");
}
