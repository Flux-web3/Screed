// In-memory candidate profile for the mock API (synthetic data only). The
// "parser" here is a stand-in: any upload whose bytes start with %PDF- or PK
// yields the same fixed items, so browser tests exercise the review flow.
import { detail } from "./applications.mjs";
import * as F from "./fixtures.mjs";

let seq = 0;
const uuid = (p) => `00000000-0000-4000-${p}-${String(++seq).padStart(12, "0")}`;
const now = () => new Date().toISOString();
const KINDS = ["experience", "education", "certifications", "projects", "languages"];
const SECTION_KIND = {
  experience: "experience",
  education: "education",
  certification: "certifications",
  project: "projects",
  language: "languages",
};
const REQUIRED = {
  experience: "title",
  education: "institution",
  certifications: "name",
  projects: "name",
  languages: "language",
};
const KNOWN = new Set(["python", "postgresql", "docker", "kubernetes", "react", "sql"]);
const ALIASES = { postgres: "postgresql", k8s: "kubernetes", reactjs: "react" };
const canon = (n) => {
  const k = n.trim().toLowerCase();
  return ALIASES[k] ?? k;
};

function state(u) {
  u.cand ??= { records: Object.fromEntries(KINDS.map((k) => [k, []])), skills: [], resumes: [] };
  return u.cand;
}

function items() {
  const item = (section, payload, confidence, excerpt) => ({
    id: uuid("d000"),
    section,
    payload,
    confidence,
    rule: `${section}:mock`,
    source_excerpt: excerpt,
    decision: "pending",
    applied_record_id: null,
  });
  return [
    item(
      "summary",
      { summary: "Backend engineer building APIs." },
      0.75,
      "Backend engineer building APIs.",
    ),
    item(
      "experience",
      {
        title: "Senior Backend Engineer",
        company: "Northwind Labs",
        location: null,
        start_date: "2021-01-01",
        end_date: null,
        is_current: true,
        achievements: ["Built FastAPI services in Python"],
        description: null,
      },
      0.8,
      "Senior Backend Engineer - Northwind Labs / Jan 2021 - Present",
    ),
    item(
      "education",
      {
        institution: null,
        qualification: "MSc Data Science",
        field_of_study: "Data Science",
        start_date: null,
        end_date: "2020-01-01",
      },
      0.5,
      "MSc Data Science 2020",
    ),
    item("skill", { name: "python", listed_in: "skills" }, 0.85, "Python"),
    item("skill", { name: "kubernetes", listed_in: "mentioned" }, 0.4, "kubernetes"),
    item(
      "language",
      { language: "Spanish", proficiency: "conversational" },
      0.8,
      "Spanish - Conversational",
    ),
  ];
}

function counts(r) {
  const c = { pending: 0, accepted: 0, rejected: 0 };
  for (const i of r.items) c[i.decision] += 1;
  return c;
}

const resumeOut = (r) => {
  const { items: _items, ...rest } = r;
  void _items;
  return { ...rest, counts: counts(r) };
};
const resumeDetail = (r) => ({ ...resumeOut(r), items: r.items });

function evidence(c, skill) {
  const out = skill.evidence.map((e) => ({ ...e, linked_by: "user" }));
  for (const r of c.records.experience) {
    const text = [r.data.title, r.data.description ?? "", ...(r.data.achievements ?? [])]
      .join(" ")
      .toLowerCase();
    if (text.includes(skill.skill_key) && !out.some((e) => e.id === r.id))
      out.push({ kind: "experience", id: r.id, label: r.data.title, linked_by: "detected" });
  }
  return out;
}

const skillOut = (c, s) => ({
  ...s,
  evidence: evidence(c, s),
  known_skill: KNOWN.has(s.skill_key),
});

function addSkill(c, name, extra = {}) {
  const key = canon(name);
  const existing = c.skills.find((s) => s.skill_key === key);
  if (existing) {
    if (extra.verification === "confirmed") existing.verification = "confirmed";
    return existing;
  }
  const skill = {
    id: uuid("5000"),
    name: KNOWN.has(key) ? key : name.trim(),
    skill_key: key,
    aliases: [],
    proficiency: null,
    years_experience: null,
    last_used_on: null,
    source: "manual",
    verification: "confirmed",
    evidence: [],
    updated_at: now(),
    ...extra,
  };
  c.skills.push(skill);
  return skill;
}

function completeness(u, c) {
  const confirmed = c.skills.filter((s) => s.verification === "confirmed");
  const sec = (key, label, weight, done, detail, action) => ({
    key,
    label,
    weight,
    done,
    detail,
    action,
  });
  const sections = [
    sec(
      "intro",
      "Headline and summary",
      10,
      Boolean(u.profile.headline && u.profile.summary),
      "",
      "/profile",
    ),
    sec(
      "experience",
      "Work experience",
      20,
      c.records.experience.length > 0,
      `${c.records.experience.length} role(s)`,
      "/profile/experience",
    ),
    sec(
      "education",
      "Education or training",
      10,
      c.records.education.length > 0,
      "",
      "/profile/experience#education",
    ),
    sec(
      "skills",
      "Confirmed skills",
      15,
      confirmed.length >= 3,
      `${confirmed.length} confirmed`,
      "/profile/skills",
    ),
    sec("evidence", "Skills backed by experience", 10, false, "", "/profile/skills"),
    sec(
      "languages",
      "Languages",
      5,
      c.records.languages.length > 0,
      "",
      "/profile/experience#languages",
    ),
    sec(
      "targets",
      "Target roles",
      15,
      false,
      "Add the job titles you are aiming for.",
      "/profile/preferences",
    ),
    sec("where", "Where and how you want to work", 5, false, "", "/profile/preferences"),
    sec(
      "availability",
      "Availability",
      5,
      Boolean(u.profile.availability),
      "",
      "/profile/preferences",
    ),
    sec("extras", "Certifications or projects", 5, false, "", "/profile/experience#projects"),
  ];
  const pending = c.resumes.reduce(
    (n, r) => n + r.items.filter((i) => i.decision === "pending").length,
    0,
  );
  return {
    score: sections.filter((s) => s.done).reduce((n, s) => n + s.weight, 0),
    sections,
    pending_review_items: pending,
    unconfirmed_skills: c.skills.length - confirmed.length,
    evidenced_skills: 0,
    explanation:
      "The score adds the weight of each completed section (weights total 100). It measures how complete your profile is, not your suitability for any job.",
    improvements: sections
      .filter((s) => !s.done)
      .map((s) => ({ label: s.label, detail: s.detail, action: s.action })),
  };
}

function syncFlat(u, c) {
  u.profile.skills = c.skills.filter((s) => s.verification === "confirmed").map((s) => s.name);
}

function status(c, name) {
  const key = canon(name);
  const s = c.skills.find((x) => x.skill_key === key);
  if (s) return s.verification === "confirmed" ? "confirmed" : "unconfirmed";
  for (const r of c.resumes)
    if (
      r.items.some(
        (i) => i.section === "skill" && i.decision === "pending" && canon(i.payload.name) === key,
      )
    )
      return "unconfirmed";
  return "missing";
}

export function handleCandidate(u, method, path, url, body, rawBody, headers, send, error) {
  const c = state(u);
  let m;
  if (path === "/v1/me/profile/overview" && method === "GET") {
    const countsBy = Object.fromEntries(KINDS.map((k) => [k, c.records[k].length]));
    countsBy.skills = c.skills.length;
    return send(200, {
      profile_version: u.profile.version ?? 1,
      counts: countsBy,
      completeness: completeness(u, c),
      resumes_pending_review: c.resumes.filter((r) => r.items.some((i) => i.decision === "pending"))
        .length,
    });
  }
  if (path === "/v1/me/profile/completeness") return send(200, completeness(u, c));
  if (path === "/v1/me/profile/skills" && method === "GET")
    return send(
      200,
      c.skills.map((s) => skillOut(c, s)),
    );
  if (path === "/v1/me/profile/skills" && method === "POST") {
    const s = addSkill(c, body.name, body.verification ? { verification: body.verification } : {});
    syncFlat(u, c);
    return send(201, skillOut(c, s));
  }
  if (path === "/v1/me/profile/skills/merge" && method === "POST") {
    const keep = c.skills.find((s) => s.id === body.keep_id);
    if (!keep) return error(404, "Skill not found");
    for (const id of body.merge_ids) {
      const other = c.skills.find((s) => s.id === id);
      if (!other || other === keep) continue;
      keep.aliases.push(other.name);
      keep.proficiency ??= other.proficiency;
      c.skills = c.skills.filter((s) => s !== other);
    }
    syncFlat(u, c);
    return send(200, skillOut(c, keep));
  }
  if ((m = path.match(/^\/v1\/me\/profile\/skills\/([\w-]+)$/))) {
    const s = c.skills.find((x) => x.id === m[1]);
    if (!s) return error(404, "Skill not found");
    if (method === "DELETE") {
      c.skills = c.skills.filter((x) => x !== s);
      syncFlat(u, c);
      return send(204);
    }
    Object.assign(s, body, body.name ? { name: body.name, skill_key: canon(body.name) } : {});
    if (body.evidence)
      s.evidence = body.evidence.map((e) => ({
        ...e,
        label: c.records.experience.find((r) => r.id === e.id)?.data.title ?? "record",
      }));
    syncFlat(u, c);
    return send(200, skillOut(c, s));
  }
  if (
    (m = path.match(
      /^\/v1\/me\/profile\/(experience|education|certifications|projects|languages)(?:\/([\w-]+))?$/,
    ))
  ) {
    const kind = m[1];
    const list = c.records[kind];
    if (!m[2] && method === "GET") return send(200, list);
    if (!m[2] && method === "POST") {
      if (!body?.[REQUIRED[kind]])
        return send(422, { detail: [{ loc: ["body", REQUIRED[kind]], msg: "Field required" }] });
      const rec = {
        id: uuid("7000"),
        kind,
        source: "manual",
        resume_id: null,
        data: body,
        created_at: now(),
        updated_at: now(),
      };
      list.push(rec);
      return send(201, rec);
    }
    const rec = list.find((r) => r.id === m[2]);
    if (!rec) return error(404, "Record not found");
    if (method === "DELETE") {
      c.records[kind] = list.filter((r) => r !== rec);
      return send(204);
    }
    rec.data = body;
    rec.updated_at = now();
    return send(200, rec);
  }
  if (path === "/v1/me/resumes" && method === "GET") return send(200, c.resumes.map(resumeOut));
  if (path === "/v1/me/resumes" && method === "POST") {
    const bytes = rawBody ?? Buffer.alloc(0);
    const head = bytes.subarray(0, 5).toString("latin1");
    if (!head.startsWith("%PDF-") && !head.startsWith("PK"))
      return send(415, {
        detail: "Only PDF and Word (.docx) files are supported.",
        code: "unsupported_type",
      });
    const name = decodeURIComponent(String(headers["x-filename"] ?? "resume"));
    const dup = c.resumes.find((r) => r._size === bytes.length && r.filename === name);
    if (dup)
      return send(409, {
        detail: "You already imported this file.",
        code: "duplicate_resume",
        existing_resume_id: dup.id,
      });
    const resume = {
      id: uuid("a000"),
      filename: name,
      file_type: head.startsWith("PK") ? "docx" : "pdf",
      size_bytes: bytes.length,
      page_count: 1,
      status: "parsed",
      error_code: null,
      error_message: null,
      warnings: ["contact_details_not_kept"],
      parser_version: "resume-rules-1",
      label: null,
      created_at: now(),
      reviewed_at: null,
      items: items(),
    };
    Object.defineProperty(resume, "_size", { value: bytes.length, enumerable: false });
    c.resumes.unshift(resume);
    return send(201, resumeDetail(resume));
  }
  if ((m = path.match(/^\/v1\/me\/resumes\/([\w-]+)(\/finish|\/items\/([\w-]+))?$/))) {
    const r = c.resumes.find((x) => x.id === m[1]);
    if (!r) return error(404, "Resume not found");
    if (!m[2] && method === "GET") return send(200, resumeDetail(r));
    if (!m[2] && method === "PATCH") return ((r.label = body.label), send(200, resumeDetail(r)));
    if (!m[2] && method === "DELETE") {
      c.resumes = c.resumes.filter((x) => x !== r);
      if (url.searchParams.get("remove_records") === "true")
        for (const k of KINDS) c.records[k] = c.records[k].filter((rec) => rec.resume_id !== r.id);
      return send(204);
    }
    if (m[2] === "/finish") {
      r.items = [];
      r.status = "reviewed";
      r.reviewed_at = now();
      return send(200, resumeDetail(r));
    }
    const item = r.items.find((i) => i.id === m[3]);
    if (!item) return error(404, "Item not found");
    if (item.decision !== "pending")
      return send(409, { detail: "This item was already reviewed.", code: "already_decided" });
    if (body.decision === "reject") {
      item.decision = "rejected";
      return send(200, item);
    }
    const payload = { ...item.payload, ...(body.edits ?? {}) };
    const kind = SECTION_KIND[item.section];
    if (kind) {
      if (!payload[REQUIRED[kind]])
        return send(422, {
          detail: `Fill in the missing or invalid fields before accepting: ${REQUIRED[kind]}`,
          code: "needs_edit",
        });
      const rec = {
        id: uuid("7000"),
        kind,
        source: "resume",
        resume_id: r.id,
        data: payload,
        created_at: now(),
        updated_at: now(),
      };
      c.records[kind].push(rec);
      item.applied_record_id = rec.id;
    } else if (item.section === "skill") {
      const s = addSkill(c, payload.name, {
        source: "resume",
        verification: body.confirm === false ? "unconfirmed" : "confirmed",
      });
      item.applied_record_id = s.id;
      syncFlat(u, c);
    } else if (item.section === "summary") {
      u.profile.summary = payload.summary;
    }
    item.payload = payload;
    item.decision = "accepted";
    return send(200, item);
  }
  if ((m = path.match(/^\/v1\/me\/career-fit\/jobs\/([\w-]+)$/))) {
    const job = F.JOBS.find((j) => j.id === m[1]);
    if (!job) return error(404, "Job not found");
    const skills = (job.skills ?? []).map((s) => ({
      skill: s,
      status: status(c, s),
      evidence: [],
    }));
    const cnt = { confirmed: 0, unconfirmed: 0, missing: 0 };
    for (const s of skills) cnt[s.status] += 1;
    return send(200, {
      job_id: job.id,
      job_title: job.title,
      skills,
      requirements: [],
      related_experience: [],
      stated_experience_months: 0,
      roles_without_dates: 0,
      alignment: [],
      counts: cnt,
      explanation: `Your profile shows ${cnt.confirmed} of the ${skills.length} skills this job lists.`,
      note: "A requirement marked missing means your profile does not show it yet. It is not an assessment of whether you are qualified.",
    });
  }
  if (path === "/v1/me/career-fit") {
    const out = {};
    for (const id of url.searchParams.getAll("job_ids")) {
      const job = F.JOBS.find((j) => j.id === id);
      if (!job) continue;
      const st = (job.skills ?? []).map((s) => status(c, s));
      out[id] = {
        total: st.length,
        confirmed: st.filter((s) => s === "confirmed").length,
        unconfirmed: st.filter((s) => s === "unconfirmed").length,
        missing: st.filter((s) => s === "missing").length,
      };
    }
    return send(200, out);
  }
  if (path === "/v1/me/skill-gaps") {
    const titles = c.records.experience.map((r) => r.data.title).slice(0, 1);
    return send(200, {
      target_titles: titles,
      basis: titles.length ? "latest_role" : "none",
      jobs_considered: titles.length ? 3 : 0,
      insufficient_market_data: true,
      skills: titles.length
        ? [{ skill: "python", status: status(c, "python"), evidence: [], jobs: 2, share: 0.67 }]
        : [],
      note: "Only 3 open jobs match your target titles; demand figures are not reliable yet. A requirement marked missing means your profile does not show it yet. It is not an assessment of whether you are qualified.",
    });
  }
  if ((m = path.match(/^\/v1\/me\/applications\/([\w-]+)\/materials$/)) && method === "PUT") {
    const app = (u.applications ?? []).find((a) => a.id === m[1]);
    if (!app) return error(404, "Not found");
    const resume = c.resumes.find((r) => r.id === body.resume_document_id);
    if (body.resume_document_id && !resume) return error(404, "Resume not found");
    app.resume_document_id = body.resume_document_id ?? null;
    app.resume_name = resume ? resume.label || resume.filename : null;
    app.profile_version = body.record_profile_version ? (u.profile.version ?? 1) : null;
    return send(200, detail(app));
  }
  return false;
}

/** For the prep mock: a skill's status and the user's experience records. */
export function candidateView(u) {
  const c = state(u);
  return {
    status: (name) => status(c, name),
    experience: c.records.experience,
    projects: c.records.projects,
    skills: c.skills,
  };
}
