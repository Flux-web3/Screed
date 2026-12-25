// In-memory application workspace for the mock API (synthetic data only).
import * as F from "./fixtures.mjs";

const UNSENT = ["interested", "preparing"];
const CLOSED = ["rejected", "withdrawn"];
const STATUSES = [
  ...UNSENT,
  "applied",
  "assessment",
  "interview",
  "offer",
  "rejected",
  "withdrawn",
];
const RESPONSE = ["assessment", "interview", "offer", "rejected"];
let seq = 0;
const uuid = (prefix) => `00000000-0000-4000-${prefix}-${String(++seq).padStart(12, "0")}`;
const now = () => new Date().toISOString();

function key(company, title) {
  const norm = (v) =>
    (v || "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
  return `${norm(company)}|${norm(title)}`;
}

function jobState(app) {
  if (!app.job_id) return null;
  const job = F.JOBS.find((j) => j.id === app.job_id);
  if (!job) return null;
  return {
    state: job.status === "closed" ? "expired" : "active",
    job_status: job.status,
    closed_reason: job.status === "closed" ? "expired" : null,
    closes_at: null,
    duplicate_of_job_id: null,
  };
}

function out(app) {
  const { interviews, events, reminders, contacts, vacancy, _key, ...rest } = app;
  for (const k of ["offer", "follow_up_draft", "follow_up_dismissed"]) delete rest[k];
  void events;
  void contacts;
  void vacancy;
  void reminders;
  void _key;
  const next = interviews
    .filter((i) => i.status === "scheduled" && i.scheduled_at >= now())
    .map((i) => i.scheduled_at)
    .sort()[0];
  return { ...rest, job_state: jobState(app), next_interview_at: next ?? null };
}

const DAY = 86_400_000;
const day = (at) => new Date(at).toISOString().slice(0, 10);

/** A small stand-in for the API's rules: enough to show every state in a browser test. */
export function followUp(app) {
  const sent = app.events
    .filter((e) => e.kind === "follow_up_cleared" && e.details.outcome === "sent")
    .map((e) => {
      const answer = app.events.find(
        (x) => x.details.direction === "received" && x.created_at > e.created_at,
      );
      return {
        event_id: e.id,
        sent_at: e.occurred_at,
        channel: e.details.channel ?? null,
        note: e.note,
        answered_at: answer?.occurred_at ?? null,
        answered_by: answer?.kind ?? null,
      };
    })
    .reverse();
  const plan = {
    state: "waiting",
    message: "There is no date to count from yet.",
    warnings: [],
    suggestion: null,
    posting_no_contact: null,
    posting_answer_time: null,
    sent,
    draft: app.follow_up_draft ?? null,
  };
  if (isOver(app)) return { ...plan, state: "over", message: "This application is closed." };
  if (UNSENT.includes(app.status))
    return { ...plan, state: "not_sent", message: "Follow-ups start once you have applied." };
  if (app.next_follow_up_at) {
    const early =
      app.employer_reply_by && app.next_follow_up_at.slice(0, 10) <= app.employer_reply_by;
    return {
      ...plan,
      state: "planned",
      message: "You planned a follow-up.",
      warnings: early ? ["This is before the day they said they would answer by."] : [],
    };
  }
  if (app.no_follow_up)
    return {
      ...plan,
      state: "blocked",
      message: "You recorded that they asked not to be contacted.",
    };
  if (app.interviews.some((i) => i.status === "scheduled" && i.scheduled_at > now()))
    return { ...plan, message: "Your next interview is planned. Follow up after it." };
  const from = sent[0]?.sent_at ?? `${app.applied_on}T09:00:00Z`;
  const general = !app.employer_reply_by;
  const on = general
    ? Date.parse(from) + (sent.length ? 7 : 10) * DAY
    : Date.parse(app.employer_reply_by) + DAY;
  const basis = `${from}|${app.employer_reply_by}`;
  const reason = general
    ? `You applied on ${day(from)}, and they gave no answer time: a follow-up about 10 days later is common.`
    : `They said they would answer by ${app.employer_reply_by}. Write only after that.`;
  const suggestion = {
    rule: general ? "after_application" : "reply_by",
    on: day(on),
    at: new Date(Math.max(on, Date.now() + DAY)).toISOString(),
    due: on <= Date.now(),
    reason,
    general,
    evidence: general
      ? [
          { label: `You applied on ${day(from)}`, source: "history", quote: null },
          { label: "General guidance, not this employer's rule", source: "guidance", quote: null },
        ]
      : [{ label: `Answer by ${app.employer_reply_by}`, source: "you", quote: null }],
  };
  return app.follow_up_dismissed === basis
    ? {
        ...plan,
        state: "dismissed",
        message: "You dismissed the suggestion for this stage.",
        suggestion,
      }
    : { ...plan, state: "suggested", message: reason, suggestion, basis };
}

const yearly = (o) => {
  const times = { year: 1, month: 12, week: 52 }[o.pay_period];
  return o.amount && times ? String(Number(o.amount) * times) : null;
};
const offerOut = (o) => (o ? { ...o, yearly: yearly(o) } : null);

const isOver = (app) => Boolean(app.archived_at) || CLOSED.includes(app.status);

export function detail(app, apps = []) {
  return {
    ...out(app),
    other_attempts: apps
      .filter((a) => a !== app && a.job_id && a.job_id === app.job_id)
      .map(({ id, status, applied_on, archived_at, created_at }) => ({
        id,
        status,
        applied_on,
        archived_at,
        created_at,
      })),
    interviews: app.interviews,
    contacts: app.contacts,
    vacancy: app.vacancy,
    events: timeline(app),
    reminders: app.reminders,
    reminders_active: false,
    follow_up: { ...followUp(app), basis: undefined },
    offer: offerOut(app.offer),
  };
}

/** Latest occurrence first; of entries for the same moment, the later one. */
const timeline = (app) =>
  [...app.events].reverse().sort((a, b) => Date.parse(b.occurred_at) - Date.parse(a.occurred_at));

const ACTIVITY = [
  "email",
  "message",
  "call",
  "meeting",
  "assessment_received",
  "assessment_started",
  "assessment_completed",
  "offer_received",
  "offer_negotiated",
  "offer_accepted",
  "offer_declined",
  "note",
];

function event(app, kind, extra = {}) {
  const at = now();
  app.events.push({
    id: uuid("e000"),
    kind,
    from_status: null,
    to_status: null,
    details: {},
    via: "web",
    actor: "you",
    note: null,
    occurred_at: at,
    created_at: at,
    contact_id: null,
    correctable: [...ACTIVITY, "status_changed"].includes(kind),
    retracted: false,
    original_occurred_at: null,
    original_note: null,
    corrections: [],
    ...extra,
  });
}

function setStatus(app, status, body = {}) {
  if (status === app.status) return;
  const at = body.occurred_at ?? now();
  event(app, "status_changed", {
    from_status: app.status,
    to_status: status,
    note: body.status_note ?? null,
    ...(body.occurred_at ? { occurred_at: at } : {}),
  });
  app.status = status;
  app.status_changed_at = at;
  if (UNSENT.includes(status)) {
    app.applied_on = app.submission_channel = app.confirmation_reference = null;
    app.first_response_at = null;
  } else if (!app.applied_on && !CLOSED.includes(status)) {
    app.applied_on = at.slice(0, 10);
  }
  if (app.applied_on && !app.first_response_at && RESPONSE.includes(status))
    app.first_response_at = at;
}

const FIELDS = [
  "company_name",
  "job_title",
  "application_url",
  "location",
  "source",
  "applied_on",
  "submission_channel",
  "confirmation_reference",
  "deadline_on",
  "employer_reply_by",
  "no_follow_up",
];

const LISTS = ["responsibilities", "requirements", "preferred", "skills"];
const VACANCY = [
  "description",
  "work_mode",
  "employment_type",
  "salary_text",
  "salary_min",
  "salary_max",
  "salary_currency",
  "salary_period",
  ...LISTS,
];

const contact = (values) => ({
  id: uuid("c100"),
  role: "other",
  name: null,
  email: null,
  phone: null,
  note: null,
  created_at: now(),
  updated_at: now(),
  ...values,
});

/** What the user confirmed, and for each value whether it was read or typed. */
function vacancyOf(values, method, proposals = {}, source_url = null) {
  const provenance = {};
  for (const name of VACANCY) {
    const value = values[name];
    if (value == null || value.length === 0) continue;
    const read = proposals[name];
    provenance[name] =
      name === "description"
        ? { origin: "given" }
        : read && String(read.value) === String(value)
          ? { origin: "extracted", confidence: read.confidence, excerpt: read.excerpt }
          : read
            ? { origin: "user", replaced: read.value }
            : { origin: "user" };
  }
  return {
    method,
    source_url,
    ...Object.fromEntries(VACANCY.map((n) => [n, values[n] ?? (LISTS.includes(n) ? [] : null)])),
    provenance,
    suggestions: {},
    confirmed_at: now(),
    updated_at: now(),
  };
}

function rate(n, d) {
  return d < 5
    ? { value: null, numerator: n, denominator: d, reason: "needs at least 5 applications" }
    : { value: Math.round((n / d) * 10000) / 10000, numerator: n, denominator: d, reason: null };
}

const offerItem = (a) => ({
  ...offerOut(a.offer),
  application_id: a.id,
  company_name: a.company_name,
  job_title: a.job_title,
  application_status: a.status,
  archived: Boolean(a.archived_at),
});
const OFFER = [
  "received_on",
  "respond_by",
  "amount",
  "currency",
  "pay_period",
  "extra_pay",
  "benefits",
  "location",
  "work_mode",
  "employment_type",
  "start_on",
  "notes",
];

/** Handle /v1/me/applications*; returns true when handled. */
export function handleApplications(u, method, path, url, body, send, error) {
  if (!path.startsWith("/v1/me/applications")) return false;
  u.applications ??= [];
  const apps = u.applications;
  let m;
  if (path === "/v1/me/applications" && method === "GET") {
    const q = (url.searchParams.get("q") || "").toLowerCase();
    const statuses = url.searchParams.getAll("status");
    const archived = url.searchParams.get("archived") === "true";
    let items = apps
      .filter((a) => Boolean(a.archived_at) === archived)
      .filter((a) => !q || `${a.company_name} ${a.job_title}`.toLowerCase().includes(q));
    const counts = {};
    for (const a of items) counts[a.status] = (counts[a.status] || 0) + 1;
    if (statuses.length) items = items.filter((a) => statuses.includes(a.status));
    items = [...items].sort((a, b) => (a.updated_at < b.updated_at ? 1 : -1));
    send(200, { items: items.map(out), total: items.length, counts });
    return true;
  }
  if (path === "/v1/me/applications" && method === "POST") {
    let { job_id, from_saved, confirm_distinct, ...values } = body || {};
    let job = null;
    if (job_id) {
      job = F.JOBS.find((j) => j.id === job_id);
      if (!job) return (error(404, "Job not found"), true);
      if (from_saved && !u.saved.has(job_id)) return (error(404, "Saved job not found"), true);
      const mine = apps.filter((a) => a.job_id === job_id);
      const existing = mine.find((a) => !isOver(a)) ?? mine.at(-1);
      if (existing && !(isOver(existing) && confirm_distinct)) {
        const before = isOver(existing);
        send(409, {
          detail: before
            ? "You applied for this job before"
            : "You already track an application for this job",
          code: before ? "previous_attempt" : "already_tracked",
          existing_application_id: existing.id,
        });
        return true;
      }
      values = {
        company_name: job.company?.name ?? "Unknown company",
        job_title: job.title,
        application_url: job.apply_url,
        location: job.location_text,
        source: "SCREED",
        ...values,
      };
    } else {
      if (!values.company_name || !values.job_title)
        return (error(422, "company_name and job_title are required"), true);
      const similar = apps.find((a) => a._key === key(values.company_name, values.job_title));
      if (similar && !body.confirm_distinct) {
        send(409, {
          detail: "You already track an application to this company for this title",
          code: "similar_application",
          existing_application_id: similar.id,
        });
        return true;
      }
    }
    const t = now();
    const unsent = UNSENT.includes(values.status);
    const app = {
      id: uuid("a000"),
      job_id: job ? job.id : null,
      company_name: values.company_name,
      job_title: values.job_title,
      application_url: values.application_url ?? null,
      location: values.location ?? null,
      source: values.source ?? null,
      applied_on: unsent ? null : (values.applied_on ?? t.slice(0, 10)),
      submission_channel: values.submission_channel ?? null,
      confirmation_reference: values.confirmation_reference ?? null,
      archived_at: null,
      status: values.status ?? "applied",
      status_changed_at: t,
      first_response_at: null,
      deadline_on: values.deadline_on ?? null,
      employer_reply_by: values.employer_reply_by ?? null,
      no_follow_up: false,
      offer: null,
      notes: values.notes ?? null,
      next_follow_up_at: values.next_follow_up_at ?? null,
      follow_up_note: values.follow_up_note ?? null,
      created_at: t,
      updated_at: t,
      interviews: [],
      events: [],
      reminders: [],
      contacts: (values.contacts ?? []).map(contact),
      vacancy: null,
      _key: key(values.company_name, values.job_title),
    };
    event(app, "created", { to_status: app.status });
    apps.push(app);
    send(201, detail(app, apps));
    return true;
  }
  if (path === "/v1/me/applications/overview") {
    const by_status = {};
    const live = apps.filter((a) => !a.archived_at);
    for (const a of live) by_status[a.status] = (by_status[a.status] || 0) + 1;
    const t = now();
    const open = live.filter((a) => !CLOSED.includes(a.status));
    send(200, {
      total: live.length,
      archived: apps.length - live.length,
      by_status,
      upcoming_interviews: live.flatMap((a) =>
        a.interviews
          .filter((i) => i.status === "scheduled" && i.scheduled_at >= t)
          .map((i) => ({ ...i, company_name: a.company_name, job_title: a.job_title })),
      ),
      overdue_follow_ups: open
        .filter((a) => a.next_follow_up_at && a.next_follow_up_at < t)
        .map(out),
      follow_ups_due_soon: open
        .filter((a) => a.next_follow_up_at && a.next_follow_up_at >= t)
        .map(out),
      suggested_follow_ups: open.flatMap((a) => {
        const { state, suggestion } = followUp(a);
        if (state !== "suggested" || Date.parse(suggestion.on) > Date.now() + 7 * DAY) return [];
        return [
          {
            ...suggestion,
            application_id: a.id,
            company_name: a.company_name,
            job_title: a.job_title,
          },
        ];
      }),
      interviews_to_review: live.flatMap((a) =>
        a.interviews
          .filter((i) => i.status !== "cancelled" && i.scheduled_at < t && !i.review)
          .map((i) => ({ ...i, company_name: a.company_name, job_title: a.job_title })),
      ),
      offers_to_answer: live
        .filter((a) => a.offer && ["open", "negotiating"].includes(a.offer.status))
        .map(offerItem),
      undelivered_reminders: open.flatMap((a) =>
        a.reminders
          .filter((r) => r.status === "failed")
          .map((r) => ({
            ...r,
            application_id: a.id,
            company_name: a.company_name,
            job_title: a.job_title,
          })),
      ),
      deadlines: open.filter((a) => a.deadline_on && UNSENT.includes(a.status)).map(out),
      recently_updated: [...live].reverse().slice(0, 5).map(out),
    });
    return true;
  }
  if (path === "/v1/me/applications/offers") {
    send(200, apps.filter((a) => a.offer).map(offerItem));
    return true;
  }
  if (path === "/v1/me/applications/activity") {
    const q = (url.searchParams.get("q") || "").toLowerCase();
    const kinds = url.searchParams.getAll("kind");
    const statuses = url.searchParams.getAll("status");
    const all = apps
      .filter((a) => !a.archived_at)
      .filter((a) => !q || `${a.company_name} ${a.job_title}`.toLowerCase().includes(q))
      .filter((a) => !statuses.length || statuses.includes(a.status))
      .flatMap((a) =>
        timeline(a).map((e) => ({
          ...e,
          application_id: a.id,
          company_name: a.company_name,
          job_title: a.job_title,
        })),
      )
      .filter((e) => !kinds.length || kinds.includes(e.kind))
      .sort((a, b) => Date.parse(b.occurred_at) - Date.parse(a.occurred_at));
    const offset = Number(url.searchParams.get("offset") || 0);
    const limit = Number(url.searchParams.get("limit") || 50);
    send(200, { items: all.slice(offset, offset + limit), total: all.length });
    return true;
  }
  if (path === "/v1/me/applications/calendar") {
    const [start, end] = ["start", "end"].map((k) => Date.parse(url.searchParams.get(k)));
    const within = (at) => Date.parse(at) >= start && Date.parse(at) < end;
    const items = apps
      .filter((a) => !a.archived_at)
      .flatMap((a) => {
        const base = {
          at: null,
          on: null,
          application_id: a.id,
          job_id: a.job_id,
          company_name: a.company_name,
          job_title: a.job_title,
          application_status: a.status,
          detail: null,
          duration_minutes: null,
          note: null,
          done: false,
        };
        return [
          ...a.interviews
            .filter((i) => i.status !== "cancelled" && within(i.scheduled_at))
            .map((i) => ({
              ...base,
              kind: i.kind === "assessment" ? "assessment" : "interview",
              at: i.scheduled_at,
              detail: i.kind,
              duration_minutes: i.duration_minutes,
              done: i.status === "completed",
            })),
          ...(a.next_follow_up_at && within(a.next_follow_up_at)
            ? [{ ...base, kind: "follow_up", at: a.next_follow_up_at, note: a.follow_up_note }]
            : []),
          ...(a.offer?.respond_by &&
          a.offer.status === "open" &&
          within(`${a.offer.respond_by}T12:00:00Z`)
            ? [{ ...base, kind: "offer_deadline", on: a.offer.respond_by }]
            : []),
          ...(a.deadline_on && UNSENT.includes(a.status) && within(`${a.deadline_on}T12:00:00Z`)
            ? [{ ...base, kind: "deadline", on: a.deadline_on }]
            : []),
        ];
      });
    send(200, { items });
    return true;
  }
  if (path === "/v1/me/applications/analytics") {
    const by_status = {};
    const sent = apps.filter((a) => a.applied_on);
    for (const a of sent) by_status[a.status] = (by_status[a.status] || 0) + 1;
    const interviewed = sent.filter((a) => ["interview", "offer"].includes(a.status)).length;
    const responded = sent.filter((a) => a.first_response_at).length;
    const group = (field) =>
      [...new Set(sent.map((a) => a[field] ?? null))].map((name) => {
        const of = sent.filter((a) => (a[field] ?? null) === name);
        const count = (test) => rate(of.filter(test).length, of.length);
        return {
          name,
          total: of.length,
          response_rate: count((a) => a.first_response_at),
          interview_rate: count((a) => ["interview", "offer"].includes(a.status)),
          offer_rate: count((a) => a.status === "offer"),
        };
      });
    send(200, {
      range: { start: url.searchParams.get("start"), end: url.searchParams.get("end") },
      total: sent.length,
      by_status,
      over_time: sent.length ? [{ week: "2026-12-14", applications: sent.length }] : [],
      interview_rate: rate(interviewed, sent.length),
      offer_rate: rate(by_status.offer || 0, sent.length),
      response_rate: rate(responded, sent.length),
      average_days_to_response: null,
      responses_measured: responded,
      time_in_stage: [...UNSENT, "applied", "assessment", "interview", "offer"].map((stage) => {
        const there = sent.filter((a) => a.status === stage).length;
        return {
          stage,
          median_days: stage === "applied" ? 6.5 : null,
          measured: stage === "applied" ? 3 : 0,
          there_now: there,
          longest_now_days: there ? 21 : null,
        };
      }),
      by_source: group("source"),
      other_sources: 0,
      by_channel: group("submission_channel"),
      follow_ups: { applications: 0, answered: rate(0, 0) },
      upcoming_interviews: 0,
      outstanding_follow_ups: 0,
      definitions: {
        applications: "Applications you marked as sent, including archived ones.",
        interview_rate: "Applications that reached Interview or Offer, divided by all.",
        offer_rate: "Applications at Offer, divided by all.",
        response_rate: "Applications the employer answered, divided by those old enough.",
        average_days_to_response: "Mean days to first response; needs 3 responses.",
        time_in_stage: "Half of the finished stays were shorter than this, half longer.",
        breakdown: "A higher rate is a hint, not proof that it works better.",
        follow_ups: "It does not show that the follow-up was the reason.",
        minimum_sample: "Rates need at least 5 applications.",
      },
    });
    return true;
  }
  if (path === "/v1/me/applications/by-job") {
    const ids = url.searchParams.getAll("job_id");
    send(
      200,
      ids.flatMap((id) => {
        const mine = apps.filter((a) => a.job_id === id);
        const a = mine.find((x) => !isOver(x)) ?? mine.at(-1);
        if (!a) return [];
        const archived = Boolean(a.archived_at);
        return [{ job_id: id, application_id: a.id, status: a.status, archived }];
      }),
    );
    return true;
  }
  if ((m = path.match(/^\/v1\/me\/applications\/([0-9a-f-]{36})(\/.*)?$/))) {
    const app = apps.find((a) => a.id === m[1]);
    if (!app) return (error(404, "Application not found"), true);
    const rest = m[2] || "";
    const t = now();
    if ((rest === "/archive" || rest === "/restore") && method === "POST") {
      const archive = rest === "/archive";
      if (archive !== Boolean(app.archived_at)) {
        app.archived_at = archive ? t : null;
        event(app, archive ? "archived" : "restored");
      }
      return (send(200, detail(app, apps)), true);
    }
    if (app.archived_at && !["GET", "DELETE"].includes(method)) {
      send(409, { detail: "Restore this application to change it", code: "archived" });
      return true;
    }
    if (!rest && method === "GET") return (send(200, detail(app, apps)), true);
    if (!rest && method === "DELETE") {
      u.applications = apps.filter((a) => a !== app);
      send(204);
      return true;
    }
    if (!rest && method === "PATCH") {
      if (body.status) setStatus(app, body.status, body);
      const changed = FIELDS.filter((f) => f in body && body[f] !== app[f]);
      for (const f of changed) app[f] = body[f];
      if (changed.length) event(app, "details_updated", { details: { fields: changed } });
      if ("notes" in body && body.notes !== app.notes) {
        app.notes = body.notes;
        event(app, "note_updated", { details: { cleared: !app.notes } });
      }
      if ("next_follow_up_at" in body && body.next_follow_up_at !== app.next_follow_up_at) {
        app.next_follow_up_at = body.next_follow_up_at;
        app.follow_up_note = body.follow_up_note ?? null;
        event(app, app.next_follow_up_at ? "follow_up_set" : "follow_up_cleared");
        app.reminders = app.reminders.filter((r) => r.kind !== "follow_up");
        if (app.next_follow_up_at)
          app.reminders.push({
            id: uuid("b200"),
            kind: "follow_up",
            interview_id: null,
            remind_at: app.next_follow_up_at,
            deliver_at: app.next_follow_up_at,
            note: app.follow_up_note,
            status: "pending",
            status_reason: null,
            sent_at: null,
          });
      }
      app.updated_at = t;
      return (send(200, detail(app, apps)), true);
    }
    if (rest === "/follow-up" && method === "POST") {
      if (!app.next_follow_up_at && !(body.unplanned && body.outcome === "sent")) {
        send(409, { detail: "No follow-up is set for this application", code: "no_follow_up" });
        return true;
      }
      event(app, "follow_up_cleared", {
        details: { outcome: body.outcome, channel: body.channel, at: app.next_follow_up_at },
        note: body.reason ?? null,
        contact_id: body.contact_id ?? null,
        ...(body.sent_at ? { occurred_at: body.sent_at } : {}),
      });
      if (body.outcome === "sent") app.follow_up_draft = null;
      app.next_follow_up_at = body.next_follow_up_at ?? null;
      app.follow_up_note = body.follow_up_note ?? null;
      app.reminders = app.reminders.filter((r) => r.kind !== "follow_up");
      app.updated_at = t;
      return (send(200, detail(app, apps)), true);
    }
    if (rest === "/follow-up/dismiss-suggestion" && method === "POST") {
      const { state, basis } = followUp(app);
      if (state !== "suggested") {
        send(409, { detail: "There is no suggestion to dismiss", code: "no_suggestion" });
        return true;
      }
      app.follow_up_dismissed = basis;
      event(app, "follow_up_dismissed", { note: body.reason ?? null });
      return (send(200, detail(app, apps)), true);
    }
    if (rest === "/follow-up/message") {
      const to = app.contacts.find((c) => c.id === url.searchParams.get("contact_id"));
      send(200, {
        purpose: url.searchParams.get("purpose") || "application",
        contact_id: to?.id ?? null,
        contact_name: to?.name ?? null,
        contact_email: to?.email ?? null,
        subject: `${app.job_title} application`,
        body: `Hello${to?.name ? ` ${to.name}` : ""},\n\nI applied for the ${app.job_title} role at ${app.company_name} and would like to ask where things stand.\n\nKind regards,\n${u.profile?.display_name ?? "[your name]"}`,
        based_on: [`the ${app.job_title} role at ${app.company_name}`],
        missing: to ? [] : ["The name of a contact, so the greeting can be personal"],
      });
      return true;
    }
    if (rest === "/follow-up/draft") {
      if (method === "PUT") {
        app.follow_up_draft = { subject: body.subject ?? "", body: body.body, updated_at: t };
        event(app, "follow_up_drafted");
      } else app.follow_up_draft = null;
      return (send(200, detail(app, apps)), true);
    }
    if (rest === "/offer") {
      if (method === "DELETE") app.offer = null;
      else {
        if (body.amount && !body.currency)
          return (error(422, "Say which currency the amount is in"), true);
        const first = !app.offer;
        app.offer ??= {
          status: "open",
          created_at: t,
          ...Object.fromEntries(OFFER.map((k) => [k, null])),
        };
        Object.assign(app.offer, body, { updated_at: t });
        event(app, first ? "offer_received" : "offer_updated");
        if (first && !isOver(app)) setStatus(app, "offer");
      }
      return (send(200, detail(app, apps)), true);
    }
    if (rest === "/interviews" && method === "POST") {
      app.interviews.push({
        id: uuid("b100"),
        application_id: app.id,
        scheduled_at: body.scheduled_at,
        duration_minutes: body.duration_minutes ?? null,
        kind: body.kind ?? "video",
        location: body.location ?? null,
        interviewer: body.interviewer ?? null,
        notes: body.notes ?? null,
        preparation: body.preparation ?? null,
        round: body.round ?? null,
        label: body.label ?? null,
        timezone: body.timezone ?? null,
        contact_id: body.contact_id ?? null,
        instructions: body.instructions ?? null,
        review: null,
        status: "scheduled",
        created_at: t,
        updated_at: t,
      });
      event(app, "interview_scheduled");
      if ([...UNSENT, "applied", "assessment"].includes(app.status)) setStatus(app, "interview");
      app.updated_at = t;
      return (send(201, detail(app, apps)), true);
    }
    if ((m = rest.match(/^\/interviews\/([0-9a-f-]{36})$/)) && method === "PATCH") {
      const interview = app.interviews.find((i) => i.id === m[1]);
      if (!interview) return (error(404, "Interview not found"), true);
      const { reason, ...values } = body;
      const was = interview.scheduled_at;
      Object.assign(interview, values, { updated_at: t });
      event(
        app,
        body.status === "completed"
          ? "interview_completed"
          : body.status === "cancelled"
            ? "interview_cancelled"
            : "interview_updated",
        {
          note: reason ?? null,
          details: was === interview.scheduled_at ? {} : { was, at: interview.scheduled_at },
        },
      );
      return (send(200, detail(app, apps)), true);
    }
    if ((m = rest.match(/^\/interviews\/([0-9a-f-]{36})\/review$/)) && method === "PUT") {
      const interview = app.interviews.find((i) => i.id === m[1]);
      if (!interview) return (error(404, "Interview not found"), true);
      if (interview.scheduled_at > t) {
        send(409, {
          detail: "You can review an interview once it has taken place",
          code: "interview_not_over",
        });
        return true;
      }
      interview.review = { ...body, reviewed_at: t };
      interview.status = "completed";
      event(app, "interview_reviewed");
      return (send(200, detail(app, apps)), true);
    }
    if (rest === "/contacts" && method === "POST") {
      if (!body.name && !body.email && !body.phone)
        return (error(422, "A contact needs a name, an email address or a phone number"), true);
      const added = contact(body);
      app.contacts.push(added);
      event(app, "contact_added", { contact_id: added.id, details: { role: added.role } });
      return (send(201, detail(app, apps)), true);
    }
    if ((m = rest.match(/^\/contacts\/([0-9a-f-]{36})$/))) {
      const found = app.contacts.find((c) => c.id === m[1]);
      if (!found) return (error(404, "Contact not found"), true);
      if (method === "DELETE") {
        app.contacts = app.contacts.filter((c) => c !== found);
        for (const e of app.events) if (e.contact_id === found.id) e.contact_id = null;
        event(app, "contact_removed", { details: { role: found.role } });
      } else {
        Object.assign(found, body, { updated_at: t });
        event(app, "contact_updated", { contact_id: found.id, details: { role: found.role } });
      }
      return (send(200, detail(app, apps)), true);
    }
    if (rest === "/activity" && method === "POST") {
      if (body.occurred_at && Date.parse(body.occurred_at) > Date.now() + 300_000)
        return (error(422, "occurred_at cannot be in the future"), true);
      event(app, body.kind, {
        note: body.note ?? null,
        contact_id: body.contact_id ?? null,
        details: body.direction ? { direction: body.direction } : {},
        ...(body.occurred_at ? { occurred_at: body.occurred_at } : {}),
      });
      if (body.reply_by) app.employer_reply_by = body.reply_by;
      if (body.status) setStatus(app, body.status, { occurred_at: body.occurred_at });
      app.updated_at = t;
      return (send(201, detail(app, apps)), true);
    }
    if ((m = rest.match(/^\/events\/([0-9a-f-]{36})\/correct$/)) && method === "POST") {
      const e = app.events.find((x) => x.id === m[1]);
      if (!e) return (error(404, "Entry not found"), true);
      if (!e.corrections.length) {
        e.original_occurred_at = e.occurred_at;
        e.original_note = e.note;
      }
      for (const f of ["occurred_at", "note", "contact_id", "retracted"])
        if (f in body) e[f] = body[f];
      e.corrections.push({
        via: "web",
        occurred_at: e.occurred_at,
        note: e.note,
        retracted: e.retracted,
        created_at: t,
      });
      return (send(200, detail(app, apps)), true);
    }
    if (rest === "/vacancy" && method === "PATCH") {
      const was = app.vacancy;
      app.vacancy = vacancyOf(body, was?.method ?? "manual", was?.suggestions, was?.source_url);
      event(app, "vacancy_updated");
      return (send(200, detail(app, apps)), true);
    }
    if (rest === "/reminders" && method === "POST") {
      app.reminders.push({
        id: uuid("b200"),
        kind: "custom",
        interview_id: null,
        remind_at: body.remind_at,
        deliver_at: body.remind_at,
        note: body.note ?? null,
        status: "pending",
        status_reason: null,
        sent_at: null,
        // How a browser test gets a reminder that Telegram did not take.
        ...(body.note === "undelivered" ? { status: "failed", undelivered: true } : {}),
      });
      event(app, "reminder_added");
      return (send(201, detail(app, apps)), true);
    }
    if ((m = rest.match(/^\/reminders\/([0-9a-f-]{36})\/retry$/)) && method === "POST") {
      const r = app.reminders.find((x) => x.id === m[1]);
      if (!r) return (error(404, "Reminder not found"), true);
      Object.assign(r, { status: "pending", undelivered: false });
      return (send(200, detail(app, apps)), true);
    }
    if ((m = rest.match(/^\/reminders\/([0-9a-f-]{36})$/)) && method === "DELETE") {
      const r = app.reminders.find((x) => x.id === m[1]);
      if (!r) return (error(404, "Reminder not found"), true);
      r.status = "cancelled";
      event(app, "reminder_cancelled");
      return (send(200, detail(app, apps)), true);
    }
  }
  return (error(404, "Not Found"), true);
}

/** Reads "Title: value" lines, enough to stand in for the API's rules in a browser test. */
function read(text, link) {
  const line = (label) => text?.match(new RegExp(`^${label}: *(.+)$`, "im"));
  const found = {};
  const put = (name, m, confidence, value = m?.[1]) => {
    if (m) found[name] = { value, confidence, rule: "mock", excerpt: m[0].slice(0, 160) };
  };
  put("job_title", line("Job title"), 0.95);
  put("company_name", line("Company"), 0.95);
  put("location", line("Location"), 0.7);
  put("deadline_on", line("Deadline"), 0.9);
  put("salary_text", line("Pay"), 0.4);
  put("requirements", line("Requirements"), 0.8, line("Requirements")?.[1].split("; "));
  if (link) put("application_url", [link, link], 0.9);
  return found;
}

/** Handle /v1/me/captures*; returns true when handled. */
export function handleCaptures(u, method, path, body, headers, send, error) {
  if (!path.startsWith("/v1/me/captures")) return false;
  u.captures ??= [];
  u.applications ??= [];
  const show = (c) => {
    const job = c.source_url && F.JOBS.find((j) => F.detail(j).apply_url === c.source_url);
    const title = c.proposals.job_title?.value;
    const company = c.proposals.company_name?.value;
    return {
      ...c,
      matched_job: job
        ? { id: job.id, title: job.title, company_name: job.company?.name, status: job.status }
        : null,
      already_tracked: u.applications
        .filter((a) => title && a._key === key(company, title))
        .map((a) => ({
          id: a.id,
          job_title: a.job_title,
          company_name: a.company_name,
          status: a.status,
          archived_at: a.archived_at,
        })),
      // The real rules are tested in the API; this is enough to show their answers.
      origin: !c.source_url
        ? null
        : c.source_url.startsWith("https://t.me/")
          ? {
              kind: "community",
              name: "Telegram",
              note: "This is a post on Telegram, not the employer's own page.",
            }
          : { kind: "website", name: new URL(c.source_url).hostname, note: null },
      warnings: /registration fee/i.test(c.description ?? "")
        ? [
            {
              code: "asks_for_money",
              level: "high",
              message: "It seems to ask applicants for money.",
              excerpt: c.description.split("\n").find((l) => /registration fee/i.test(l)),
            },
          ]
        : [],
    };
  };
  const add = (method, url, text) => {
    const capture = {
      id: uuid("ca00"),
      method,
      source_url: url ?? null,
      description: text ?? null,
      proposals: read(text, url),
      application_id: null,
      created_at: now(),
    };
    u.captures.push(capture);
    send(201, show(capture));
    return true;
  };
  if (path === "/v1/me/captures" && method === "GET")
    return (send(200, u.captures.filter((c) => !c.application_id).map(show)), true);
  if (path === "/v1/me/captures/file" && method === "POST")
    return add("file", headers["x-source-url"], body.raw.toString("utf8"));
  if (path === "/v1/me/captures" && method === "POST") {
    if (body.url && !/^https?:\/\/[^/]+\.[^/]+/.test(body.url)) {
      send(422, { detail: "This is not a link to a web page", code: "invalid_link" });
      return true;
    }
    return add(body.method ?? (body.text ? "text" : "url"), body.url, body.text);
  }
  const m = path.match(/^\/v1\/me\/captures\/([0-9a-f-]{36})(\/confirm)?$/);
  const capture = m && u.captures.find((c) => c.id === m[1]);
  if (!capture) return (error(404, "Capture not found"), true);
  if (method === "GET") return (send(200, show(capture)), true);
  if (method === "DELETE") {
    u.captures = u.captures.filter((c) => c !== capture);
    send(204);
    return true;
  }
  const values = Object.fromEntries(Object.entries(body).filter(([, v]) => v !== null));
  return handleApplications(
    u,
    "POST",
    "/v1/me/applications",
    null,
    values,
    (status, created) => {
      if (status !== 201) return send(status, created);
      const app = u.applications.find((a) => a.id === created.id);
      app.vacancy = vacancyOf(values, capture.method, capture.proposals, capture.source_url);
      capture.application_id = app.id;
      send(201, detail(app, u.applications));
    },
    error,
  );
}

export { STATUSES };
