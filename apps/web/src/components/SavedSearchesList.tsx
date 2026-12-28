"use client";

import Link from "next/link";
import { useState } from "react";

import { api, errorMessage } from "@/lib/client";
import type { SavedSearchOut } from "@/lib/api/types";
import { describeSearch, searchHref } from "@/lib/search";

import { EmptyState } from "./States";

export function SavedSearchesList({ initial }: { initial: SavedSearchOut[] }) {
  const [items, setItems] = useState(initial);
  const [status, setStatus] = useState<string | null>(null);
  async function run(action: () => Promise<void>, done: string) {
    setStatus(null);
    try {
      await action();
      setStatus(done);
    } catch (caught) {
      setStatus(errorMessage(caught));
    }
  }
  if (items.length === 0) {
    return (
      <EmptyState title="No saved searches yet">
        <p>
          Run a search, then choose “Save search” to be told when SCREED finds more jobs that match
          it.
        </p>
        <Link className="button" href="/jobs">
          Search jobs
        </Link>
      </EmptyState>
    );
  }
  return (
    <>
      <ul className="panel panel--flush rows">
        {items.map((item) => (
          <li key={item.id}>
            <div className="item">
              <div className="item__main">
                <Link className="item__title" href={searchHref(item.query)}>
                  {item.name}
                </Link>
                <span className="small muted">{describeSearch(item.query)}</span>
              </div>
              <span className="row">
                <label className="check">
                  <input
                    type="checkbox"
                    checked={item.alerts_enabled}
                    onChange={(event) => {
                      const enabled = event.target.checked;
                      const previous = items;
                      setItems((all) =>
                        all.map((i) => (i.id === item.id ? { ...i, alerts_enabled: enabled } : i)),
                      );
                      void run(
                        async () => {
                          try {
                            const updated = await api<SavedSearchOut>(
                              `me/saved-searches/${item.id}`,
                              { method: "PATCH", body: { alerts_enabled: enabled } },
                            );
                            setItems((all) => all.map((i) => (i.id === item.id ? updated : i)));
                          } catch (caught) {
                            setItems(previous);
                            throw caught;
                          }
                        },
                        enabled
                          ? `Alerts on for “${item.name}”.`
                          : `Alerts off for “${item.name}”.`,
                      );
                    }}
                  />
                  Alerts
                </label>
                <button
                  type="button"
                  className="button button--small button--secondary"
                  onClick={() =>
                    run(async () => {
                      await api(`me/saved-searches/${item.id}`, { method: "DELETE" });
                      setItems((all) => all.filter((i) => i.id !== item.id));
                    }, `Deleted “${item.name}”.`)
                  }
                >
                  Delete
                </button>
              </span>
            </div>
          </li>
        ))}
      </ul>
      <p role="status" className="small">
        {status}
      </p>
    </>
  );
}
