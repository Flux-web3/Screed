"use client";

import { useRouter } from "next/navigation";
import { Fragment, useRef, useState, type FormEvent } from "react";

import type { PreferenceOut } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import {
  EMPLOYMENT_TYPE_LABELS,
  JOB_FUNCTION_LABELS,
  SENIORITY_LABELS,
  WORK_MODE_LABELS,
  label,
} from "@/lib/format";
import {
  MAX_PROFILES,
  emptyForm,
  formFromProfile,
  payloadFromForm,
  type PreferenceForm,
} from "@/lib/preferences";
import { REMOTE_AREAS, REMOTE_AREA_LABELS } from "@/lib/places";
import { EMPLOYMENT_TYPES, JOB_FUNCTIONS, SENIORITIES, WORK_MODES } from "@/lib/search";

import { Status } from "./States";

type Editing = { id: string | null; version?: number; form: PreferenceForm } | null;

export function PreferenceManager({
  profiles,
  startOpen = false,
  startWith = null,
}: {
  profiles: PreferenceOut[];
  /** Setup opens the form at once: there is nothing to list yet. */
  startOpen?: boolean;
  /** The profile whose form is open at once, for a link that says "Edit". */
  startWith?: PreferenceOut | null;
}) {
  const router = useRouter();
  const [editing, setEditing] = useState<Editing>(
    startWith
      ? { id: startWith.id, version: startWith.version, form: formFromProfile(startWith) }
      : startOpen
        ? { id: null, form: emptyForm() }
        : null,
  );
  const [message, setMessage] = useState<{ text: string; tone: "success" | "error" } | null>(null);
  const [busy, setBusy] = useState(false);
  const [deleting, setDeleting] = useState<PreferenceOut | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const atLimit = profiles.length >= MAX_PROFILES;

  const close = () => {
    setEditing(null);
    // The address that opened the form would open it again on a reload.
    if (window.location.pathname === "/preferences" && window.location.search)
      window.history.replaceState(null, "", "/preferences");
  };

  const act = async (work: () => Promise<unknown>, success: string) => {
    setBusy(true);
    setMessage(null);
    try {
      await work();
      setMessage({ text: success, tone: "success" });
      router.refresh();
      return true;
    } catch (caught) {
      setMessage({ text: errorMessage(caught), tone: "error" });
      return false;
    } finally {
      setBusy(false);
    }
  };

  const onSave = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!editing) return;
    const payload = payloadFromForm(editing.form);
    const ok = await act(
      () =>
        editing.id
          ? api(`me/preferences/${editing.id}`, {
              method: "PUT",
              body: { ...payload, expected_version: editing.version },
            })
          : api("me/preferences", {
              method: "POST",
              body: { ...payload, make_default: profiles.length === 0 },
            }),
      editing.id ? "Profile updated. Recalculate to refresh its matches." : "Profile created.",
    );
    if (ok) close();
  };

  return (
    <div className="stack">
      <Status message={message?.text ?? null} tone={message?.tone} />
      {!editing ? (
        <div className="row row--between">
          <p className="small muted">
            {profiles.length} of {MAX_PROFILES} profiles used.
          </p>
          <button
            type="button"
            className="button"
            disabled={atLimit || busy}
            onClick={() => setEditing({ id: null, form: emptyForm() })}
          >
            New preference profile
          </button>
        </div>
      ) : null}
      {atLimit && !editing ? (
        <p className="small muted">
          You have reached the limit of {MAX_PROFILES} profiles. Delete one to add another.
        </p>
      ) : null}

      {editing ? (
        <PreferenceEditor
          editing={editing}
          busy={busy}
          onChange={(form) => setEditing({ ...editing, form })}
          onCancel={close}
          onSubmit={onSave}
        />
      ) : null}

      <ul className="list-plain stack">
        {profiles.map((profile) => (
          <li key={profile.id} className="card stack">
            <div className="row row--between">
              <h2>{profile.name}</h2>
              <div className="row">
                {profile.is_default ? <span className="badge">Default</span> : null}
                <span className={`badge ${profile.is_active ? "badge--strong" : "badge--closed"}`}>
                  {profile.is_active ? "Active" : "Inactive"}
                </span>
              </div>
            </div>
            <ProfileSummary profile={profile} />
            <p className="small muted">
              Matches: {profile.matching.status.replace(/_/g, " ")}
              {(profile.notifications as { include_in_alerts?: boolean }).include_in_alerts ===
              false
                ? ". Excluded from alerts"
                : ""}
            </p>
            <div className="row">
              <button
                type="button"
                className="button button--secondary button--small"
                disabled={busy}
                onClick={() =>
                  setEditing({
                    id: profile.id,
                    version: profile.version,
                    form: formFromProfile(profile),
                  })
                }
              >
                Edit<span className="visually-hidden"> {profile.name}</span>
              </button>
              <button
                type="button"
                className="button button--secondary button--small"
                disabled={busy}
                onClick={() =>
                  act(
                    () =>
                      api(
                        `me/preferences/${profile.id}/${profile.is_active ? "deactivate" : "activate"}`,
                        { method: "POST" },
                      ),
                    profile.is_active ? "Profile deactivated." : "Profile activated.",
                  )
                }
              >
                {profile.is_active ? "Deactivate" : "Activate"}
                <span className="visually-hidden"> {profile.name}</span>
              </button>
              {!profile.is_default ? (
                <button
                  type="button"
                  className="button button--secondary button--small"
                  disabled={busy}
                  onClick={() =>
                    act(
                      () => api(`me/preferences/${profile.id}/default`, { method: "POST" }),
                      "Default profile changed.",
                    )
                  }
                >
                  Make default<span className="visually-hidden"> {profile.name}</span>
                </button>
              ) : null}
              {profile.is_active ? (
                <button
                  type="button"
                  className="button button--secondary button--small"
                  disabled={busy}
                  onClick={() =>
                    act(
                      () => api(`me/preferences/${profile.id}/recalculate`, { method: "POST" }),
                      "Matches recalculated.",
                    )
                  }
                >
                  Recalculate<span className="visually-hidden"> {profile.name}</span>
                </button>
              ) : null}
              <button
                type="button"
                className="button button--danger button--small"
                disabled={busy}
                onClick={() => {
                  setDeleting(profile);
                  dialog.current?.showModal();
                }}
              >
                Delete<span className="visually-hidden"> {profile.name}</span>
              </button>
            </div>
          </li>
        ))}
      </ul>

      <dialog ref={dialog} aria-labelledby="delete-title" onClose={() => setDeleting(null)}>
        <h2 id="delete-title">Delete “{deleting?.name}”?</h2>
        <p>Its stored matches are removed. Saved jobs and alert history are kept.</p>
        <div className="row">
          <button
            type="button"
            className="button button--danger"
            onClick={async () => {
              const target = deleting;
              dialog.current?.close();
              if (target)
                await act(
                  () => api(`me/preferences/${target.id}`, { method: "DELETE" }),
                  "Profile deleted.",
                );
            }}
          >
            Delete profile
          </button>
          <button
            type="button"
            className="button button--secondary"
            onClick={() => dialog.current?.close()}
          >
            Cancel
          </button>
        </div>
      </dialog>
    </div>
  );
}

/** What a profile asks for, in the words used to set it up. */
function ProfileSummary({ profile }: { profile: PreferenceOut }) {
  const form = formFromProfile(profile);
  const named = (values: string[], labels: Record<string, string>) =>
    values.map((value) => label(labels, value)).join(", ");
  const facts = [
    ["Titles", form.titles],
    ["Functions", named(form.job_functions, JOB_FUNCTION_LABELS)],
    ["Seniority", named(form.seniorities, SENIORITY_LABELS)],
    ["Type", named(form.employment_types, EMPLOYMENT_TYPE_LABELS)],
    ["Arrangement", named(form.work_modes, WORK_MODE_LABELS)],
    ["Where", [form.locations, form.countries].filter(Boolean).join(", ")],
    ["Remote, open to", named(form.remote_areas, REMOTE_AREA_LABELS)],
    ["Required skills", form.required_skills],
    ["Avoid", [form.excluded_skills, form.excluded_keywords].filter(Boolean).join(", ")],
    [
      "Minimum salary",
      form.salary_minimum &&
        `${form.salary_currency} ${form.salary_minimum} per ${form.salary_period}`,
    ],
  ].filter((fact) => fact[1]);
  if (!facts.length) return null;
  return (
    <dl className="deflist deflist--wide small">
      {facts.map(([name, value]) => (
        <Fragment key={name}>
          <dt>{name}</dt>
          <dd>{value}</dd>
        </Fragment>
      ))}
    </dl>
  );
}

function PreferenceEditor({
  editing,
  busy,
  onChange,
  onCancel,
  onSubmit,
}: {
  editing: NonNullable<Editing>;
  busy: boolean;
  onChange: (form: PreferenceForm) => void;
  onCancel: () => void;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
}) {
  const form = editing.form;
  const set = <K extends keyof PreferenceForm>(key: K, value: PreferenceForm[K]) =>
    onChange({ ...form, [key]: value });
  const toggle = (
    key: "job_functions" | "seniorities" | "employment_types" | "work_modes" | "remote_areas",
    value: string,
  ) =>
    set(
      key,
      form[key].includes(value) ? form[key].filter((v) => v !== value) : [...form[key], value],
    );
  const text = (key: keyof PreferenceForm, title: string, hint?: string) => (
    <div className="field">
      <label htmlFor={`pref-${key}`}>{title}</label>
      <input
        id={`pref-${key}`}
        type="text"
        value={String(form[key])}
        onChange={(e) => set(key, e.target.value as never)}
        aria-describedby={hint ? `pref-${key}-hint` : undefined}
      />
      {hint ? (
        <span id={`pref-${key}-hint`} className="hint">
          {hint}
        </span>
      ) : null}
    </div>
  );
  const group = (
    key: "job_functions" | "seniorities" | "employment_types" | "work_modes" | "remote_areas",
    title: string,
    options: readonly string[],
    labels: Record<string, string>,
  ) => (
    <fieldset>
      <legend>{title}</legend>
      <div className="checks">
        {options.map((value) => (
          <label key={value}>
            <input
              type="checkbox"
              checked={form[key].includes(value)}
              onChange={() => toggle(key, value)}
            />
            {label(labels, value)}
          </label>
        ))}
      </div>
    </fieldset>
  );
  return (
    <form className="panel form" onSubmit={onSubmit} aria-labelledby="editor-title">
      <h2 id="editor-title">{editing.id ? "Edit profile" : "New profile"}</h2>
      <div className="field">
        <label htmlFor="pref-name">Profile name</label>
        <input
          id="pref-name"
          type="text"
          required
          maxLength={80}
          value={form.name}
          onChange={(e) => set("name", e.target.value)}
        />
      </div>
      {text("titles", "Job titles", "Comma-separated, e.g. Backend Engineer, Platform Engineer")}
      {group("job_functions", "Job functions", JOB_FUNCTIONS, JOB_FUNCTION_LABELS)}
      {group("seniorities", "Seniority", SENIORITIES, SENIORITY_LABELS)}
      {group("employment_types", "Employment type", EMPLOYMENT_TYPES, EMPLOYMENT_TYPE_LABELS)}
      {group("work_modes", "Work arrangement", WORK_MODES, WORK_MODE_LABELS)}
      <div>
        {group("remote_areas", "Remote jobs open to", REMOTE_AREAS, REMOTE_AREA_LABELS)}
        <p className="hint places-hint">
          Tick every region whose remote jobs you can take. Remote jobs limited to other places are
          then left out. Your own countries always count, and so do jobs open worldwide.
        </p>
      </div>
      <div className="grid-2">
        {text("countries", "Countries", "Where you may work, comma-separated, e.g. Nigeria, Ghana")}
        {text("locations", "Cities or regions")}
        {text("required_skills", "Required skills")}
        {text("preferred_skills", "Nice-to-have skills")}
        {text("excluded_skills", "Skills to avoid")}
        {text("excluded_keywords", "Keywords to avoid")}
      </div>
      <div>
        <label className="check">
          <input
            type="checkbox"
            checked={form.willing_to_relocate}
            onChange={(e) => set("willing_to_relocate", e.target.checked)}
          />
          Willing to relocate
        </label>
      </div>
      <fieldset>
        <legend>Minimum salary (optional)</legend>
        <div className="grid-3">
          {text("salary_minimum", "Amount")}
          {text(
            "salary_currency",
            "Currency",
            "Three letters, e.g. NGN. Jobs in other currencies are not converted.",
          )}
          <div className="field">
            <label htmlFor="pref-period">Per</label>
            <select
              id="pref-period"
              value={form.salary_period}
              onChange={(e) => set("salary_period", e.target.value)}
            >
              {["year", "month", "week", "day", "hour"].map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>
        </div>
        <label className="check">
          <input
            type="checkbox"
            checked={form.salary_strict}
            onChange={(e) => set("salary_strict", e.target.checked)}
          />
          Exclude jobs below this salary
        </label>
      </fieldset>
      <fieldset>
        <legend>Alerts</legend>
        <div className="stack">
          <label className="check">
            <input
              type="checkbox"
              checked={form.include_in_alerts}
              onChange={(e) => set("include_in_alerts", e.target.checked)}
            />
            Include this profile’s matches in alerts
          </label>
          <div className="field">
            <label htmlFor="pref-alert-score">Minimum score for this profile</label>
            <input
              id="pref-alert-score"
              type="number"
              min={0}
              max={100}
              value={form.alert_min_score}
              onChange={(e) => set("alert_min_score", e.target.value)}
              aria-describedby="pref-alert-score-hint"
            />
            <span id="pref-alert-score-hint" className="hint">
              Leave empty to use your account’s alert setting.
            </span>
          </div>
        </div>
      </fieldset>
      <div className="form__actions">
        <button type="submit" className="button" disabled={busy}>
          {busy ? "Saving…" : "Save profile"}
        </button>
        <button type="button" className="button button--secondary" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
