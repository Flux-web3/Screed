// In-memory application workspace for the mock API (synthetic data only).
import * as F from "./fixtures.mjs";

const STATUSES = [
  "started",
  "applied",
  "screening",
  "assessment",
  "interview",
  "offer",
  "rejected",
  "withdrawn",
];
const RESPONSE = ["screening", "assessment", "interview", "offer", "rejected"];
const running = (a) => !["rejected", "withdrawn"].includes(a.status) && !a.archived_at;
const isOpen = (offer) => ["open", "negotiating"].includes(offer.decision);
const PER_YEAR = { year: 1, month: 12, week: 52 };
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
  const job = F.findJob(app.job_id);
  if (!job) return null;
  return {
    state: job.status === "closed" ? "expired" : "active",
    job_status: job.status,
    closed_reason: job.status === "closed" ? "expired" : null,
    closes_at: null,
    duplicate_of_job_id: null,
  };
}

/** As in the API: false until the user says that they applied. */
function wasSent(app) {
  if (app.status !== "withdrawn") return app.status !== "started";
  return app.events.findLast((e) => e.kind === "status_changed")?.from_status !== "started";
}

function out(app) {
  const { interviews, events, reminders, contacts, offer, _key, ...rest } = app;
  void contacts;
  void offer;
  void events;
  void reminders;
  void _key;
  const next = interviews
    .filter((i) => running(app) && i.status === "scheduled" && i.scheduled_at >= now())
    .map((i) => i.scheduled_at)
    .sort()[0];
  return { ...rest, sent: wasSent(app), job_state: jobState(app), next_interview_at: next ?? null };
}

export function detail(app) {
  return {
    ...out(app),
    interviews: app.interviews,
    contacts: app.contacts,
    offer: app.offer,
    events: [...app.events].reverse(),
    reminders: app.reminders,
    reminders_active: false,
  };
}

function event(app, kind, extra = {}) {
  app.events.push({
    id: uuid("e000"),
    kind,
    from_status: null,
    to_status: null,
    details: {},
    via: "web",
    actor: "you",
    created_at: now(),
    ...extra,
  });
}

function setStatus(app, status) {
  if (status === app.status) return;
  const sent = wasSent(app);
  event(app, "status_changed", { from_status: app.status, to_status: status });
  if (!sent && !["started", "withdrawn"].includes(status)) app.applied_on = now().slice(0, 10);
  app.status = status;
  app.status_changed_at = now();
  if (!app.first_response_at && RESPONSE.includes(status)) app.first_response_at = now();
}

const FIELDS = [
  "company_name",
  "job_title",
  "application_url",
  "location",
  "source",
  "applied_on",
  "contact_name",
  "contact_email",
  "contact_phone",
  "recruiter_name",
];

function rate(n, d) {
  return d < 5
    ? { value: null, numerator: n, denominator: d, reason: "needs at least 5 applications" }
    : { value: Math.round((n / d) * 10000) / 10000, numerator: n, denominator: d, reason: null };
}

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
    const fits = apps.filter(
      (a) => !q || `${a.company_name} ${a.job_title}`.toLowerCase().includes(q),
    );
    const others = fits.filter(
      (a) => archived !== !!a.archived_at && (!statuses.length || statuses.includes(a.status)),
    );
    let items = fits.filter((a) => archived === !!a.archived_at);
    const counts = {};
    for (const a of items) counts[a.status] = (counts[a.status] || 0) + 1;
    if (statuses.length) items = items.filter((a) => statuses.includes(a.status));
    items = [...items].sort((a, b) => (a.updated_at < b.updated_at ? 1 : -1));
    send(200, { items: items.map(out), total: items.length, counts, elsewhere: others.length });
    return true;
  }
  if (path === "/v1/me/applications" && method === "POST") {
    let { job_id, from_saved, confirm_distinct, ...values } = body || {};
    void confirm_distinct;
    let job = null;
    if (job_id) {
      job = F.findJob(job_id);
      if (!job) return (error(404, "Job not found"), true);
      if (from_saved && !u.saved.has(job_id)) return (error(404, "Saved job not found"), true);
      const existing = apps.find((a) => a.job_id === job_id);
      if (existing) {
        send(409, {
          detail: "You already track an application for this job",
          code: "already_tracked",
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
    const app = {
      id: uuid("a000"),
      job_id: job ? job.id : null,
      company_name: values.company_name,
      job_title: values.job_title,
      application_url: values.application_url ?? null,
      location: values.location ?? null,
      source: values.source ?? null,
      applied_on: values.applied_on ?? t.slice(0, 10),
      status: values.status ?? "applied",
      status_changed_at: t,
      first_response_at: null,
      contact_name: values.contact_name ?? null,
      contact_email: values.contact_email ?? null,
      contact_phone: values.contact_phone ?? null,
      recruiter_name: values.recruiter_name ?? null,
      notes: values.notes ?? null,
      next_follow_up_at: values.next_follow_up_at ?? null,
      follow_up_note: values.follow_up_note ?? null,
      created_at: t,
      updated_at: t,
      archived_at: null,
      contacts: [],
      offer: null,
      interviews: [],
      events: [],
      reminders: [],
      _key: key(values.company_name, values.job_title),
    };
    event(app, "created", { to_status: app.status });
    apps.push(app);
    send(201, detail(app));
    return true;
  }
  if (path === "/v1/me/applications/reviewed" && method === "POST") {
    u.reviewed = (u.reviewed ?? 0) + 1;
    send(204);
    return true;
  }
  if (path === "/v1/me/applications/start" && method === "POST") {
    const answer = (app) => {
      send(200, { job_id: app.job_id, application_id: app.id, status: app.status });
      return true;
    };
    const existing = apps.find((a) => a.job_id === body.job_id);
    if (existing) return answer(existing);
    const quiet = (code) => {
      if (code === 201) answer(apps.at(-1));
    };
    return handleApplications(
      u,
      method,
      "/v1/me/applications",
      url,
      { job_id: body.job_id, status: "started" },
      quiet,
      error,
    );
  }
  if (path === "/v1/me/applications/overview") {
    const by_status = {};
    const board = apps.filter((a) => !a.archived_at);
    for (const a of board) by_status[a.status] = (by_status[a.status] || 0) + 1;
    const t = now();
    const open = apps.filter(running);
    send(200, {
      total: apps.length,
      archived: apps.length - board.length,
      by_status,
      upcoming_interviews: open.flatMap((a) =>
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
      recently_updated: [...board].reverse().slice(0, 5).map(out),
    });
    return true;
  }
  if (path === "/v1/me/applications/interviews") {
    const upcoming = apps
      .filter(running)
      .flatMap((a) =>
        a.interviews
          .filter((i) => i.status === "scheduled" && i.scheduled_at >= now())
          .map((i) => ({ ...i, company_name: a.company_name, job_title: a.job_title })),
      );
    send(
      200,
      upcoming.sort((a, b) => a.scheduled_at.localeCompare(b.scheduled_at)),
    );
    return true;
  }
  if (path === "/v1/me/applications/calendar") {
    const [start, end] = ["start", "end"].map((k) => Date.parse(url.searchParams.get(k)));
    const within = (at) => Date.parse(at) >= start && Date.parse(at) < end;
    const items = apps.flatMap((a) => {
      const closed = !running(a);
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
          .filter(
            (i) =>
              i.status !== "cancelled" &&
              !(closed && i.status === "scheduled") &&
              within(i.scheduled_at),
          )
          .map((i) => ({
            ...base,
            kind: i.kind === "assessment" ? "assessment" : "interview",
            at: i.scheduled_at,
            detail: i.kind,
            duration_minutes: i.duration_minutes,
            done: i.status === "completed",
          })),
        ...(!closed && a.next_follow_up_at && within(a.next_follow_up_at)
          ? [{ ...base, kind: "follow_up", at: a.next_follow_up_at, note: a.follow_up_note }]
          : []),
        ...(!closed && a.offer?.respond_by && isOpen(a.offer) && within(a.offer.respond_by)
          ? [{ ...base, kind: "offer_deadline", on: a.offer.respond_by }]
          : []),
      ];
    });
    send(200, { items });
    return true;
  }
  if (path === "/v1/me/applications/analytics") {
    const sent = apps.filter(wasSent);
    const by_status = {};
    for (const a of sent) by_status[a.status] = (by_status[a.status] || 0) + 1;
    const interviewed = sent.filter((a) => ["interview", "offer"].includes(a.status)).length;
    const responded = sent.filter((a) => a.first_response_at).length;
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
      upcoming_interviews: 0,
      outstanding_follow_ups: 0,
      definitions: {
        interview_rate: "Applications that reached Interview or Offer, divided by all.",
        offer_rate: "Applications at Offer, divided by all.",
        response_rate: "Applications the employer answered, divided by those old enough.",
        average_days_to_response: "Mean days to first response; needs 3 responses.",
        minimum_sample: "Rates need at least 5 applications.",
      },
    });
    return true;
  }
  if (path === "/v1/me/applications/offers") {
    const order = (o) => `${isOpen(o) ? 0 : 1}${o.respond_by ?? "9999"}`;
    const items = apps
      .filter((a) => a.offer)
      .map((a) => ({
        ...a.offer,
        application_id: a.id,
        company_name: a.company_name,
        job_title: a.job_title,
        location: a.location,
        application_status: a.status,
        archived: !!a.archived_at,
      }));
    send(
      200,
      items.sort((a, b) => order(a).localeCompare(order(b))),
    );
    return true;
  }
  if (path === "/v1/me/applications/by-job") {
    const ids = url.searchParams.getAll("job_id");
    send(
      200,
      apps
        .filter((a) => a.job_id && ids.includes(a.job_id))
        .map((a) => ({ job_id: a.job_id, application_id: a.id, status: a.status })),
    );
    return true;
  }
  if ((m = path.match(/^\/v1\/me\/applications\/([0-9a-f-]{36})(\/.*)?$/))) {
    const app = apps.find((a) => a.id === m[1]);
    if (!app) return (error(404, "Application not found"), true);
    const rest = m[2] || "";
    const t = now();
    if (!rest && method === "GET") return (send(200, detail(app)), true);
    if (!rest && method === "DELETE") {
      u.applications = apps.filter((a) => a !== app);
      send(204);
      return true;
    }
    if (!rest && method === "PATCH") {
      const changed = FIELDS.filter((f) => f in body && body[f] !== app[f]);
      for (const f of changed) app[f] = body[f];
      if (changed.length) event(app, "details_updated", { details: { fields: changed } });
      if ("notes" in body && body.notes !== app.notes) {
        app.notes = body.notes;
        event(app, "note_updated", { details: { cleared: !app.notes } });
      }
      const archive = (on) => {
        if (on === !!app.archived_at) return;
        app.archived_at = on ? t : null;
        event(app, on ? "archived" : "unarchived");
      };
      if (body.status && body.status !== app.status) {
        archive(false);
        setStatus(app, body.status);
      }
      if (typeof body.archived === "boolean") archive(body.archived);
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
      return (send(200, detail(app)), true);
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
        status: "scheduled",
        created_at: t,
        updated_at: t,
      });
      event(app, "interview_scheduled");
      if (["applied", "screening", "assessment"].includes(app.status)) setStatus(app, "interview");
      app.updated_at = t;
      return (send(201, detail(app)), true);
    }
    if ((m = rest.match(/^\/interviews\/([0-9a-f-]{36})$/)) && method === "PATCH") {
      const interview = app.interviews.find((i) => i.id === m[1]);
      if (!interview) return (error(404, "Interview not found"), true);
      Object.assign(interview, body, { updated_at: t });
      event(
        app,
        body.status === "completed"
          ? "interview_completed"
          : body.status === "cancelled"
            ? "interview_cancelled"
            : "interview_updated",
      );
      return (send(200, detail(app)), true);
    }
    if (rest === "/contacts" && method === "POST") {
      const empty = { role: null, email: null, phone: null, note: null };
      app.contacts.push({ id: uuid("c100"), ...empty, ...body });
      event(app, "contact_added");
      return (send(201, detail(app)), true);
    }
    if ((m = rest.match(/^\/contacts\/([0-9a-f-]{36})$/))) {
      const contact = app.contacts.find((c) => c.id === m[1]);
      if (!contact) return (error(404, "Contact not found"), true);
      if (method === "DELETE") app.contacts = app.contacts.filter((c) => c !== contact);
      else Object.assign(contact, body);
      event(app, method === "DELETE" ? "contact_removed" : "contact_updated");
      return (send(200, detail(app)), true);
    }
    if (rest === "/offer" && method === "DELETE") {
      app.offer = null;
      event(app, "offer_removed");
      return (send(200, detail(app)), true);
    }
    if (rest === "/offer" && method === "PUT") {
      const amount = body.amount == null ? null : Number(body.amount);
      const per = amount ? PER_YEAR[body.pay_period] : null;
      app.offer = {
        amount,
        currency: amount ? body.currency : null,
        pay_period: amount ? body.pay_period : null,
        amount_per_year: per ? Math.round(amount * per) : null,
        benefits: body.benefits ?? null,
        received_on: body.received_on ?? null,
        respond_by: body.respond_by ?? null,
        start_on: body.start_on ?? null,
        decision: body.decision ?? "open",
        decided_on: isOpen({ decision: body.decision ?? "open" }) ? null : t.slice(0, 10),
        notes: body.notes ?? null,
      };
      event(app, "offer_updated");
      return (send(200, detail(app)), true);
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
      });
      event(app, "reminder_added");
      return (send(201, detail(app)), true);
    }
    if ((m = rest.match(/^\/reminders\/([0-9a-f-]{36})$/)) && method === "DELETE") {
      const r = app.reminders.find((x) => x.id === m[1]);
      if (!r) return (error(404, "Reminder not found"), true);
      r.status = "cancelled";
      event(app, "reminder_cancelled");
      return (send(200, detail(app)), true);
    }
  }
  return (error(404, "Not Found"), true);
}

export { STATUSES };
