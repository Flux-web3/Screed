"use client";

import { useRouter } from "next/navigation";
import { useState, useSyncExternalStore, type FormEvent } from "react";

import type { AlertSettingsOut } from "@/lib/api/types";
import { api, errorMessage } from "@/lib/client";
import { When } from "./When";

import { Status } from "./States";

const never = () => () => {};
const NO_ZONES: string[] = [];
let known: string[] | undefined;
/** Browsers and the server name different time zones, so only the browser's list is drawn. */
function browserZones(): string[] {
  try {
    known ??= Intl.supportedValuesOf("timeZone");
  } catch {
    known = NO_ZONES;
  }
  return known;
}

export function AlertSettingsForm({
  settings,
  telegramLinked,
}: {
  settings: AlertSettingsOut;
  telegramLinked: boolean;
}) {
  const router = useRouter();
  const [message, setMessage] = useState<{ text: string; tone: "success" | "error" } | null>(null);
  const [busy, setBusy] = useState(false);
  const zones = useSyncExternalStore(never, browserZones, () => NO_ZONES);
  const paused = settings.paused_until && new Date(settings.paused_until) > new Date();

  const run = async (work: () => Promise<unknown>, success: string) => {
    setBusy(true);
    setMessage(null);
    try {
      await work();
      setMessage({ text: success, tone: "success" });
      router.refresh();
    } catch (caught) {
      setMessage({ text: errorMessage(caught), tone: "error" });
    } finally {
      setBusy(false);
    }
  };

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const quietStart = String(data.get("quiet_hours_start") || "");
    const quietEnd = String(data.get("quiet_hours_end") || "");
    if (Boolean(quietStart) !== Boolean(quietEnd)) {
      setMessage({
        text: "Set both a start and an end for quiet hours, or neither.",
        tone: "error",
      });
      return;
    }
    const body = {
      enabled: data.get("enabled") === "on",
      reminders_enabled: data.get("reminders_enabled") === "on",
      frequency: String(data.get("frequency")),
      min_score: Number(data.get("min_score")),
      timezone: String(data.get("timezone") || "") || null,
      quiet_hours_start: quietStart || null,
      quiet_hours_end: quietEnd || null,
    };
    void run(
      () => api("me/notifications/settings", { method: "PATCH", body }),
      "Alert settings saved.",
    );
  };

  return (
    <div className="stack">
      <Status message={message?.text ?? null} tone={message?.tone} />
      {!telegramLinked ? (
        <p className="notice notice--warning">
          Alerts are delivered on Telegram. <a href="/telegram">Link your Telegram account</a>{" "}
          before turning them on.
        </p>
      ) : null}
      <div className="split">
        <form className="panel form" onSubmit={onSubmit} aria-labelledby="alerts-title">
          <h2 id="alerts-title">Alert settings</h2>
          <label className="check">
            <input
              type="checkbox"
              name="enabled"
              defaultChecked={settings.enabled}
              aria-describedby="enabled-hint"
            />
            <span>Send me job alerts on Telegram</span>
          </label>
          <span id="enabled-hint" className="hint">
            Off until you turn them on. You then get new jobs only; jobs found earlier stay in your
            matches.
          </span>
          <label className="check">
            <input
              type="checkbox"
              name="reminders_enabled"
              defaultChecked={settings.reminders_enabled ?? false}
              aria-describedby="reminders-hint"
            />
            <span>
              Remind me on Telegram about application follow-ups and interviews (quiet hours and
              pause apply)
            </span>
          </label>
          <span id="reminders-hint" className="hint">
            Off until you turn them on. Job alerts and reminders are separate choices.
          </span>
          <div className="grid-2">
            <div className="field">
              <label htmlFor="frequency">How often</label>
              <select
                id="frequency"
                name="frequency"
                defaultValue={settings.frequency}
                aria-describedby="frequency-hint"
              >
                <option value="immediate">As soon as a match appears</option>
                <option value="daily">Daily digest at {settings.digest_time}</option>
                <option value="weekly">Weekly digest (Mondays at {settings.digest_time})</option>
              </select>
              <span id="frequency-hint" className="hint">
                Jobs found together arrive in one message. There is no daily limit.
              </span>
            </div>
            <div className="field">
              <label htmlFor="min_score">Minimum match score</label>
              <input
                id="min_score"
                name="min_score"
                type="number"
                min={0}
                max={100}
                required
                defaultValue={settings.min_score}
              />
            </div>
            <div className="field">
              <label htmlFor="timezone">Time zone</label>
              <input
                id="timezone"
                name="timezone"
                type="text"
                list="timezones"
                defaultValue={settings.timezone}
                aria-describedby="tz-hint"
              />
              <datalist id="timezones">
                {zones.map((zone) => (
                  <option key={zone} value={zone} />
                ))}
              </datalist>
              <span id="tz-hint" className="hint">
                For example Africa/Lagos. Leave empty for UTC.
              </span>
            </div>
          </div>
          <fieldset>
            <legend>Quiet hours (optional)</legend>
            <div className="row quiet-hours">
              <label htmlFor="quiet_hours_start">From</label>
              <input
                id="quiet_hours_start"
                name="quiet_hours_start"
                type="time"
                defaultValue={settings.quiet_hours_start ?? ""}
              />
              <label htmlFor="quiet_hours_end">to</label>
              <input
                id="quiet_hours_end"
                name="quiet_hours_end"
                type="time"
                defaultValue={settings.quiet_hours_end ?? ""}
              />
            </div>
          </fieldset>
          <button type="submit" className="button tag--fit" disabled={busy}>
            {busy ? "Saving…" : "Save alert settings"}
          </button>
        </form>

        <section className="panel" aria-labelledby="pause-title">
          <h2 id="pause-title">Pause</h2>
          {paused ? (
            <>
              <p className="notice notice--warning">
                Alerts are paused until <When mid iso={settings.paused_until} />.
              </p>
              <button
                type="button"
                className="button"
                disabled={busy}
                onClick={() =>
                  run(() => api("me/notifications/resume", { method: "POST" }), "Alerts resumed.")
                }
              >
                Resume alerts now
              </button>
            </>
          ) : (
            <>
              <p className="small muted">Going away? Nothing is sent until the pause ends.</p>
              <div className="row">
                {[
                  ["1 day", 1],
                  ["1 week", 7],
                  ["30 days", 30],
                ].map(([text, days]) => (
                  <button
                    key={text as string}
                    type="button"
                    className="button button--secondary button--small"
                    disabled={busy}
                    onClick={() =>
                      run(
                        () =>
                          api("me/notifications/pause", {
                            method: "POST",
                            body: {
                              until: new Date(
                                Date.now() + (days as number) * 86_400_000,
                              ).toISOString(),
                            },
                          }),
                        `Alerts paused for ${text}.`,
                      )
                    }
                  >
                    Pause for {text}
                  </button>
                ))}
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
