"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import type { ProfileRecord, ProfileSkill } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { SKILL_LEVELS } from "@/lib/profile";

type EvidenceOption = { kind: string; id: string; label: string };

function SkillRow({
  skill,
  options,
  selected,
  onSelect,
  onChanged,
}: {
  skill: ProfileSkill;
  options: EvidenceOption[];
  selected: boolean;
  onSelect: (checked: boolean) => void;
  onChanged: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const linked = skill.evidence.filter((e) => e.linked_by === "user");
  const detected = skill.evidence.filter((e) => e.linked_by === "detected");

  async function patch(body: Record<string, unknown>) {
    setError(null);
    try {
      await api(`me/profile/skills/${skill.id}`, { method: "PATCH", body });
      onChanged();
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const years = String(data.get("years") ?? "").trim();
    const lastUsed = String(data.get("last_used_on") ?? "").trim();
    await patch({
      name: String(data.get("name") ?? "").trim() || skill.name,
      proficiency: String(data.get("proficiency") ?? "") || null,
      years_experience: years === "" ? null : Number(years),
      last_used_on: lastUsed === "" ? null : lastUsed,
      evidence: data.getAll("evidence").map((value) => {
        const [kind, id] = String(value).split(":");
        return { kind, id };
      }),
    });
    setEditing(false);
  }

  async function remove() {
    if (!window.confirm(`Remove ${skill.name} from your skills?`)) return;
    try {
      await api(`me/profile/skills/${skill.id}`, { method: "DELETE" });
      onChanged();
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }

  return (
    <li className="stack stack--tight">
      <div className="row row--between">
        <label className="check">
          <input
            type="checkbox"
            checked={selected}
            onChange={(e) => onSelect(e.target.checked)}
            aria-label={`Select ${skill.name} to merge`}
          />
          <strong>{skill.name}</strong>
          {skill.verification === "unconfirmed" ? (
            <span className="badge badge--warn">From resume, not confirmed</span>
          ) : (
            <span className="badge badge--strong">Confirmed</span>
          )}
          {skill.source === "resume" && skill.verification !== "unconfirmed" ? (
            <span className="small muted">from resume</span>
          ) : null}
        </label>
        <div className="row">
          {skill.verification === "unconfirmed" ? (
            <button
              className="button button--small"
              type="button"
              onClick={() => void patch({ verification: "confirmed" })}
            >
              Confirm
            </button>
          ) : null}
          <button
            className="button button--small button--secondary"
            type="button"
            onClick={() => setEditing((v) => !v)}
            aria-expanded={editing}
          >
            {editing ? "Close" : "Edit"}
          </button>
          <button
            className="button button--small button--danger"
            type="button"
            onClick={() => void remove()}
          >
            Remove
          </button>
        </div>
      </div>
      <div className="small muted">
        {[
          skill.proficiency ? SKILL_LEVELS.find((l) => l.value === skill.proficiency)?.label : null,
          skill.years_experience != null ? `${skill.years_experience} yrs (your estimate)` : null,
          skill.last_used_on ? `last used ${skill.last_used_on.slice(0, 7)}` : null,
          skill.aliases.length ? `also: ${skill.aliases.join(", ")}` : null,
        ]
          .filter(Boolean)
          .join(", ") || "No level or years added"}
      </div>
      <div className="tags small">
        <span className="muted">Evidence:</span>
        {skill.evidence.length === 0 ? (
          <span className="muted">none in your profile yet</span>
        ) : (
          [...linked, ...detected].map((e) => (
            <span
              key={`${e.kind}-${e.id}`}
              className="tag"
              title={e.linked_by === "user" ? "Linked by you" : "Mentioned in this record"}
            >
              {e.label}
              {e.linked_by === "detected" ? " (mentioned)" : ""}
            </span>
          ))
        )}
      </div>
      {error ? (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      ) : null}
      {editing ? (
        <form
          className="form record-form"
          onSubmit={(e) => void save(e)}
          aria-label={`Edit ${skill.name}`}
        >
          <div className="grid-2">
            <div className="field">
              <label htmlFor={`s-${skill.id}-name`}>Name</label>
              <input
                id={`s-${skill.id}-name`}
                name="name"
                defaultValue={skill.name}
                maxLength={80}
              />
            </div>
            <div className="field">
              <label htmlFor={`s-${skill.id}-level`}>Your level</label>
              <select
                id={`s-${skill.id}-level`}
                name="proficiency"
                defaultValue={skill.proficiency ?? ""}
              >
                {SKILL_LEVELS.map((l) => (
                  <option key={l.value} value={l.value}>
                    {l.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor={`s-${skill.id}-years`}>Years of experience</label>
              <input
                id={`s-${skill.id}-years`}
                name="years"
                type="number"
                min={0}
                max={60}
                step={0.5}
                defaultValue={skill.years_experience ?? ""}
              />
            </div>
            <div className="field">
              <label htmlFor={`s-${skill.id}-last`}>Last used</label>
              <input
                id={`s-${skill.id}-last`}
                name="last_used_on"
                type="date"
                defaultValue={skill.last_used_on ?? ""}
              />
            </div>
          </div>
          {options.length ? (
            <fieldset>
              <legend>Where you used it</legend>
              <div className="checks">
                {options.map((o) => (
                  <label key={`${o.kind}:${o.id}`}>
                    <input
                      type="checkbox"
                      name="evidence"
                      value={`${o.kind}:${o.id}`}
                      defaultChecked={linked.some((e) => e.id === o.id)}
                    />{" "}
                    {o.label}
                  </label>
                ))}
              </div>
            </fieldset>
          ) : null}
          <div className="row">
            <button className="button button--small" type="submit">
              Save skill
            </button>
          </div>
        </form>
      ) : null}
    </li>
  );
}

export function SkillsManager({
  skills,
  experience,
  education,
  projects,
  certifications,
}: {
  skills: ProfileSkill[];
  experience: ProfileRecord[];
  education: ProfileRecord[];
  projects: ProfileRecord[];
  certifications: ProfileRecord[];
}) {
  const router = useRouter();
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const options: EvidenceOption[] = [
    ...experience.map((r) => ({ kind: "experience", id: r.id, label: String(r.data.title) })),
    ...projects.map((r) => ({ kind: "project", id: r.id, label: String(r.data.name) })),
    ...education.map((r) => ({ kind: "education", id: r.id, label: String(r.data.institution) })),
    ...certifications.map((r) => ({ kind: "certification", id: r.id, label: String(r.data.name) })),
  ];

  function changed() {
    router.refresh();
  }

  async function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const name = String(new FormData(form).get("name") ?? "").trim();
    if (!name) return;
    setError(null);
    try {
      const skill = await api<ProfileSkill>("me/profile/skills", {
        method: "POST",
        body: { name },
      });
      setNotice(
        skill.name.toLowerCase() === name.toLowerCase()
          ? `Added ${skill.name}.`
          : `Added as ${skill.name} (the standard name for “${name}”).`,
      );
      form.reset();
      changed();
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }

  async function merge() {
    const [keep, ...rest] = selected;
    if (!keep || rest.length === 0) return;
    setError(null);
    try {
      await api("me/profile/skills/merge", {
        method: "POST",
        body: { keep_id: keep, merge_ids: rest },
      });
      setSelected([]);
      setNotice("Merged. The other names were kept as aliases.");
      changed();
    } catch (caught) {
      setError(errorMessage(caught));
    }
  }

  return (
    <div className="stack">
      <form className="search-bar" onSubmit={(e) => void add(e)} aria-label="Add a skill">
        <label className="visually-hidden" htmlFor="new-skill">
          Skill
        </label>
        <input
          id="new-skill"
          name="name"
          placeholder="Add a skill, e.g. PostgreSQL"
          maxLength={80}
        />
        <button className="button" type="submit">
          Add
        </button>
      </form>
      {notice ? (
        <p className="notice notice--success" role="status">
          {notice}
        </p>
      ) : null}
      {error ? (
        <p className="notice notice--error" role="alert">
          {error}
        </p>
      ) : null}
      {selected.length >= 2 ? (
        <div className="notice row row--between">
          <span className="grow">
            Merge {selected.length} skills into the first one you selected (
            {skills.find((s) => s.id === selected[0])?.name}).
          </span>
          <button className="button button--small" type="button" onClick={() => void merge()}>
            Merge selected
          </button>
        </div>
      ) : null}
      {skills.length === 0 ? (
        <p className="muted">No skills yet. Add them here or import a resume.</p>
      ) : (
        <ul className="panel panel--flush rows" aria-label="Your skills">
          {skills.map((skill) => (
            <SkillRow
              key={skill.id}
              skill={skill}
              options={options}
              selected={selected.includes(skill.id)}
              onSelect={(checked) =>
                setSelected((s) => (checked ? [...s, skill.id] : s.filter((id) => id !== skill.id)))
              }
              onChanged={changed}
            />
          ))}
        </ul>
      )}
    </div>
  );
}
