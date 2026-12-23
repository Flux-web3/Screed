// In-memory career documents for the mock API (synthetic data only).
// Mirrors the API's shapes closely enough for the browser tests: grounded
// lines with sources, versions, claims, comparison, analysis, downloads and
// the submitted version per application.
import { candidateView } from "./candidate.mjs";
import * as F from "./fixtures.mjs";

let seq = 0;
const uuid = (p) => `00000000-0000-4000-${p}-${String(++seq).padStart(12, "0")}`;
const lid = () => `l${++seq}`;
const now = () => new Date().toISOString();

function state(u) {
  u.docs ??= { documents: [], selections: [] };
  return u.docs;
}

const line = (text, source, placeholder = false) => ({
  id: lid(),
  text,
  source,
  original: source ? text : null,
  included: true,
  placeholder,
});
const entry = (heading, meta, lines, source = null) => ({
  id: lid(),
  heading,
  meta,
  source,
  included: true,
  lines,
});

function build(u, doc) {
  const view = candidateView(u);
  const header = {
    name: u.profile.display_name ?? null,
    headline: u.profile.headline ?? null,
    links: [],
  };
  const skills = view.skills.filter((s) => s.verification === "confirmed");
  if (doc.kind === "cover_letter") {
    const tpl = { kind: "template", id: null, field: "wording" };
    const at = doc.company_name ? ` at ${doc.company_name}` : "";
    const sections = [
      [
        "opening",
        "Opening",
        [line(`I am writing to apply for the ${doc.job_title ?? "this role"} position${at}.`, tpl)],
      ],
      [
        "relevance",
        "Why I am a fit",
        [line("[Explain in your own words why this role and employer interest you.]", null, true)],
      ],
      [
        "examples",
        "Examples",
        view.experience
          .flatMap((r) =>
            (r.data.achievements ?? []).map((a, i) =>
              line(a, { kind: "experience", id: r.id, field: `achievement:${i}` }),
            ),
          )
          .slice(0, 3),
      ],
      ["closing", "Closing", [line("Thank you for considering my application.", tpl)]],
    ];
    return {
      kind: "cover_letter",
      header,
      recipient: { company: doc.company_name, role: doc.job_title },
      sections: sections.map(([key, title, lines]) => ({
        key,
        title,
        included: true,
        entries: [entry(null, null, lines)],
      })),
    };
  }
  const sec = (key, title, entries) => ({ key, title, included: entries.length > 0, entries });
  return {
    kind: "resume",
    header,
    sections: [
      sec(
        "summary",
        "Summary",
        u.profile.summary
          ? [
              entry(null, null, [
                line(u.profile.summary, { kind: "profile", id: null, field: "summary" }),
              ]),
            ]
          : [],
      ),
      sec(
        "skills",
        "Skills",
        skills.length
          ? [
              entry(
                null,
                null,
                skills.map((s) => line(s.name, { kind: "skill", id: s.id, field: "name" })),
              ),
            ]
          : [],
      ),
      sec(
        "experience",
        "Experience",
        view.experience.map((r) =>
          entry(
            r.data.title + (r.data.company ? ` — ${r.data.company}` : ""),
            null,
            (r.data.achievements ?? []).map((a, i) =>
              line(a, { kind: "experience", id: r.id, field: `achievement:${i}` }),
            ),
            { kind: "experience", id: r.id, field: "role" },
          ),
        ),
      ),
      sec("projects", "Projects", []),
      sec("education", "Education", []),
    ],
  };
}

/** Two pages hold 60 lines here; the real count comes from the PDF layout. */
const shownLines = (content) =>
  content.sections
    .filter((s) => s.included)
    .flatMap((s) => s.entries.filter((e) => e.included).flatMap((e) => e.lines))
    .filter((l) => l.included);
const pageCount = (content) => Math.max(1, Math.ceil(shownLines(content).length / 30));

function index(content) {
  const lines = new Map();
  const entries = new Map();
  for (const s of content.sections)
    for (const e of s.entries) {
      entries.set(e.id, e);
      for (const l of e.lines) lines.set(l.id, l);
    }
  return { lines, entries };
}

function merge(prev, submitted) {
  const old = index(prev);
  return {
    ...prev,
    header: submitted.header,
    sections: submitted.sections.map((s) => ({
      key: s.key,
      title: s.title,
      included: s.included,
      entries: s.entries.map((e) => {
        const known = old.entries.get(e.id);
        return {
          id: known?.id ?? lid(),
          heading: e.heading ?? null,
          meta: e.meta ?? null,
          source: known?.source ?? null,
          included: e.included,
          lines: e.lines
            .filter((l) => l.text.trim())
            .map((l) => {
              const k = old.lines.get(l.id);
              return {
                id: k?.id ?? lid(),
                text: l.text,
                source: k?.source ?? null,
                original: k?.original ?? null,
                included: l.included,
                placeholder: Boolean(k?.placeholder && /\[[^\]]{3,}\]/.test(l.text)),
              };
            }),
        };
      }),
    })),
  };
}

function claims(content) {
  const out = [];
  for (const s of content.sections) {
    if (!s.included) continue;
    for (const e of s.entries)
      for (const l of e.lines) {
        if (!l.included || (l.original !== null && l.text === l.original)) continue;
        if (l.placeholder)
          out.push({
            line_id: l.id,
            section: s.key,
            kind: "placeholder",
            message: "Placeholder still to be written in your own words.",
          });
        else if (l.source?.kind === "template") continue;
        else {
          const figs = (l.text.match(/\d[\d,.]*%?/g) ?? []).filter(
            (f) => !(l.original ?? "").includes(f),
          );
          if (figs.length)
            out.push({
              line_id: l.id,
              section: s.key,
              kind: "figure",
              message: `Figures not in your profile: ${figs.join(", ")}. Keep them only if they are accurate.`,
            });
        }
      }
  }
  return out;
}

function comparison(first, current) {
  const a = index(first).lines;
  const b = index(current).lines;
  const edited = [],
    added = [],
    excluded = [];
  for (const l of b.values()) {
    if (!l.source) added.push({ line_id: l.id, text: l.text });
    else if (l.original !== null && l.text !== l.original)
      edited.push({ line_id: l.id, original: l.original, text: l.text });
    if (!l.included) excluded.push({ line_id: l.id, text: l.text });
  }
  const removed = [...a.values()]
    .filter((l) => !b.has(l.id))
    .map((l) => ({ line_id: l.id, text: l.text }));
  return {
    edited,
    added,
    excluded,
    removed,
    hidden_sections: current.sections
      .filter((s) => !s.included && first.sections.some((f) => f.key === s.key && f.included))
      .map((s) => s.title),
    order: current.sections.map((s) => s.key),
    first_order: first.sections.map((s) => s.key),
  };
}

function summary(s, d) {
  const latest = d.versions.at(-1);
  return {
    id: d.id,
    kind: d.kind,
    title: d.title,
    status: d.status,
    application_id: d.application_id,
    job_id: d.job_id,
    job_title: d.job_title,
    company_name: d.company_name,
    based_on_id: d.based_on_id,
    latest_version: latest.number,
    latest_version_id: latest.id,
    created_at: d.created_at,
    updated_at: d.updated_at,
  };
}

function detail(u, d, version) {
  const s = state(u);
  const submitted = new Set(s.selections.map((x) => x.version_id));
  const current = version ?? d.versions.at(-1);
  const strip = (v) => {
    const out = { ...v, submitted: submitted.has(v.id) };
    delete out.content;
    return out;
  };
  return {
    ...summary(s, d),
    pages: pageCount(current.content),
    max_pages: 2,
    requirements: d.requirements,
    current: { ...strip(current), content: current.content },
    versions: [...d.versions].reverse().map(strip),
    claims: claims(current.content),
    suggestions: u.profile.summary
      ? []
      : [
          {
            code: "summary_missing",
            message: "Add a short summary to your profile to open the resume.",
            section: "summary",
            ref: null,
            source: "rules",
          },
        ],
    comparison: comparison(d.versions[0].content, current.content),
    profile_version_now: u.profile.version ?? 1,
    generator: "documents-rules-1",
    generator_note:
      "Built by fixed rules from your own profile and this job listing, not by AI. Every line shows where it came from; nothing is added that your profile does not say.",
  };
}

function addVersion(u, d, content, origin, note = null) {
  const v = {
    id: uuid("9b01"),
    number: d.versions.length + 1,
    origin,
    note,
    profile_version: u.profile.version ?? 1,
    created_at: now(),
    content,
  };
  d.versions.push(v);
  d.updated_at = now();
  return v;
}

export function handleDocuments(u, method, path, url, body, send, error) {
  if (!path.startsWith("/v1/me/documents")) return false;
  const s = state(u);
  const find = (id) => s.documents.find((d) => d.id === id);
  const create = (body) => {
    const base = body.based_on_id ? find(body.based_on_id) : null;
    if (body.based_on_id && !base) return void error(404, "Document not found");
    const app = body.application_id
      ? (u.applications ?? []).find((a) => a.id === body.application_id)
      : null;
    if (body.application_id && !app) return void error(404, "Application not found");
    const found = F.JOBS.find((j) => j.id === (body.job_id ?? app?.job_id));
    const job = found ? F.detail(found) : null;
    const kind = base?.kind ?? body.kind ?? "resume";
    const jobTitle = app?.job_title ?? job?.title ?? base?.job_title ?? null;
    const label = kind === "cover_letter" ? "Cover letter" : "Resume";
    const d = {
      id: uuid("9b00"),
      kind,
      title: body.title ?? (jobTitle ? `${label} · ${jobTitle}` : `${label} (general)`),
      status: "active",
      application_id: app?.id ?? null,
      job_id: job?.id ?? null,
      job_title: jobTitle,
      company_name: app?.company_name ?? job?.company?.name ?? null,
      based_on_id: base?.id ?? null,
      requirements: job
        ? {
            skills: job.skills ?? [],
            required: job.required_qualifications ?? [],
            responsibilities: job.responsibilities ?? [],
            preferred: [],
          }
        : {},
      versions: [],
      created_at: now(),
      updated_at: now(),
    };
    if (base) addVersion(u, d, structuredClone(base.versions.at(-1).content), "edited", "Copied");
    else addVersion(u, d, build(u, d), "generated");
    s.documents.unshift(d);
    return d;
  };
  let m;
  if (path === "/v1/me/documents" && method === "GET") {
    const appId = url.searchParams.get("application_id");
    return send(
      200,
      s.documents
        .filter((d) => d.status === "active" && (!appId || d.application_id === appId))
        .map((d) => summary(s, d)),
    );
  }
  if (path === "/v1/me/documents" && method === "POST") {
    const d = create(body);
    if (!d) return;
    return send(201, detail(u, d));
  }
  if (
    (m = path.match(/^\/v1\/me\/documents\/applications\/([\w-]+)(?:\/(resume|cover_letter))?$/))
  ) {
    const app = (u.applications ?? []).find((a) => a.id === m[1]);
    if (!app) return error(404, "Application not found");
    const list = () =>
      s.selections
        .filter((x) => x.application_id === app.id)
        .map((x) => {
          const d = s.documents.find((doc) => doc.versions.some((v) => v.id === x.version_id));
          const v = d.versions.find((ver) => ver.id === x.version_id);
          return {
            kind: x.kind,
            document_id: d.id,
            document_title: d.title,
            version_id: v.id,
            version_number: v.number,
            profile_version: v.profile_version,
            selected_at: x.selected_at,
          };
        });
    if (method === "GET" && !m[2]) return send(200, list());
    if (method === "PUT" && m[2]) {
      const d = s.documents.find((doc) => doc.versions.some((v) => v.id === body.version_id));
      if (!d) return error(404, "Version not found");
      if (d.kind !== m[2])
        return send(422, {
          detail: "That version is not a document of this kind.",
          code: "wrong_kind",
        });
      s.selections = s.selections.filter((x) => !(x.application_id === app.id && x.kind === m[2]));
      s.selections.push({
        application_id: app.id,
        kind: m[2],
        version_id: body.version_id,
        selected_at: now(),
      });
      return send(200, list());
    }
    if (method === "DELETE" && m[2]) {
      s.selections = s.selections.filter((x) => !(x.application_id === app.id && x.kind === m[2]));
      return send(200, list());
    }
  }
  if ((m = path.match(/^\/v1\/me\/documents\/([\w-]+)$/))) {
    const d = find(m[1]);
    if (!d) return error(404, "Document not found");
    if (method === "GET") return send(200, detail(u, d));
    if (method === "PATCH") {
      Object.assign(d, body, { updated_at: now() });
      return send(200, summary(s, d));
    }
    if (method === "DELETE") {
      if (s.selections.some((x) => d.versions.some((v) => v.id === x.version_id)))
        return send(409, {
          detail:
            "A version of this document is recorded as submitted with an application. Archive it instead, or clear the application's selection first.",
          code: "document_submitted",
        });
      s.documents = s.documents.filter((x) => x !== d);
      return send(204, null);
    }
  }
  if ((m = path.match(/^\/v1\/me\/documents\/([\w-]+)\/versions$/)) && method === "POST") {
    const d = find(m[1]);
    if (!d) return error(404, "Document not found");
    const v = addVersion(
      u,
      d,
      merge(d.versions.at(-1).content, body.content),
      "edited",
      body.note ?? null,
    );
    return send(201, detail(u, d, v));
  }
  if (
    (m = path.match(/^\/v1\/me\/documents\/applications\/([\w-]+)\/prepare$/)) &&
    method === "POST"
  ) {
    const made = [];
    for (const kind of ["resume", "cover_letter"]) {
      const have = s.documents.find((d) => d.application_id === m[1] && d.kind === kind);
      const d = have ?? create({ kind, application_id: m[1] });
      if (!d) return;
      made.push(summary(s, d));
    }
    return send(200, made);
  }
  if ((m = path.match(/^\/v1\/me\/documents\/([\w-]+)\/fit$/)) && method === "POST") {
    const d = find(m[1]);
    if (!d) return error(404, "Document not found");
    const content = structuredClone(d.versions.at(-1).content);
    for (const l of shownLines(content).slice(60)) l.included = false;
    return send(200, detail(u, d, addVersion(u, d, content, "edited", "Fitted to two pages")));
  }
  if (
    (m = path.match(/^\/v1\/me\/documents\/([\w-]+)\/versions\/([\w-]+)\/send$/)) &&
    method === "POST"
  ) {
    s.sent = (s.sent ?? 0) + 1;
    return send(204, null);
  }
  if ((m = path.match(/^\/v1\/me\/documents\/([\w-]+)\/regenerate$/)) && method === "POST") {
    const d = find(m[1]);
    if (!d) return error(404, "Document not found");
    return send(201, detail(u, d, addVersion(u, d, build(u, d), "generated")));
  }
  if (
    (m = path.match(/^\/v1\/me\/documents\/([\w-]+)\/versions\/([\w-]+)(\/export)?$/)) &&
    method === "GET"
  ) {
    const d = find(m[1]);
    const v = d?.versions.find((x) => x.id === m[2]);
    if (!v) return error(404, "Version not found");
    if (!m[3]) return send(200, detail(u, d, v));
    const format = url.searchParams.get("format") ?? "pdf";
    return send(200, {
      __raw: format === "pdf" ? "%PDF-1.4\n% mock\n%%EOF\n" : "PK mock docx",
      __type:
        format === "pdf"
          ? "application/pdf"
          : "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      __disposition: `attachment; filename="Resume.${format}"`,
    });
  }
  if ((m = path.match(/^\/v1\/me\/documents\/([\w-]+)\/analysis$/)) && method === "GET") {
    const d = find(m[1]);
    if (!d) return error(404, "Document not found");
    const labels = {
      supported: "Supported by confirmed evidence and shown",
      not_shown: "In your profile but not shown in this version",
      partial: "Partial evidence (not yet confirmed)",
      not_found: "Not found in your profile",
      undetermined: "Cannot be checked automatically",
    };
    const view = candidateView(u);
    const text = JSON.stringify(d.versions.at(-1).content.sections.filter((x) => x.included));
    const skills = (d.requirements.skills ?? []).map((name) => {
      const st = view.status(name);
      const category =
        st === "confirmed"
          ? text.toLowerCase().includes(name.toLowerCase())
            ? "supported"
            : "not_shown"
          : st === "missing"
            ? "not_found"
            : "partial";
      return {
        requirement: name,
        category,
        profile_status: st,
        shown_in_document: category === "supported",
        evidence: [],
      };
    });
    return send(200, {
      available: skills.length > 0,
      message: skills.length ? null : "This document has no job listing to compare against.",
      skills,
      requirements: [],
      experience_to_strengthen: [],
      sections_to_review: [],
      counts: {},
      note: "“Not found” means your profile does not record it. That is missing information, not a judgement that you lack it: if you have it, add it to your profile.",
      labels,
    });
  }
  return error(404, "Not found");
}
