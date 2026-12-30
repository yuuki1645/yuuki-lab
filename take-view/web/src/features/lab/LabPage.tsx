/** Browse lab takes; one take opens in the analysis workbench. */

import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import LabWorkbench from "./analysis/LabWorkbench";
import { labApi, getLabSource, setLabSource, type LabSource } from "./api";
import { errorText } from "./errors";
import { L } from "./labels";
import type { LabDay, LabTakeMeta } from "./types";

function formatWhen(iso: string | null): string {
  if (!iso) return L.dash;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("ja-JP", { hour12: false });
}

function formatDuration(sec: number | null): string {
  if (sec == null || !Number.isFinite(sec)) return L.dash;
  const total = Math.max(0, Math.round(sec));
  const mins = Math.floor(total / 60);
  const rem = total % 60;
  return `${mins}:${String(rem).padStart(2, "0")}`;
}

export default function LabPage() {
  const { day: routeDay, takeId } = useParams();
  const [searchParams] = useSearchParams();
  // The workbench fetches as soon as it mounts, so the archive has to be set here.
  setLabSource(searchParams.get("source") === "ssd" ? "ssd" : searchParams.get("source") === "local" ? "local" : "public");
  useEffect(() => {
    document.title = takeId ? `${L.title} ${takeId}` : L.title;
  }, [takeId]);

  return (
    <div className="page lab-page">
      <header className="lab-header">
        <div>
          <h2 className="page-title">{L.title}</h2>
          <p className="lab-lead">{L.lead}</p>
        </div>
        {takeId && routeDay ? (
          <Link className="btn btn-ghost" to={listHref(routeDay)}>
            {L.back}
          </Link>
        ) : null}
      </header>
      {takeId && routeDay ? <LabWorkbench day={routeDay} takeId={takeId} /> : <TakeList />}
    </div>
  );
}

function takeHref(day: string, take: LabTakeMeta, source: LabSource): string {
  const params = new URLSearchParams({ source });
  if (take.side === "sim") params.set("side", "sim");
  return `/lab/${day}/${take.take_id}?${params.toString()}`;
}

function listHref(day: string): string {
  const params = new URLSearchParams({ source: getLabSource() });
  if (day) params.set("day", day);
  return `/lab?${params.toString()}`;
}

/** Day tabs and the takes of the chosen day. */
function TakeList() {
  const [searchParams, setSearchParams] = useSearchParams();
  const selectedDay = searchParams.get("day") || "";
  const [days, setDays] = useState<LabDay[]>([]);
  const [root, setRoot] = useState("");
  const [available, setAvailable] = useState(true);
  const [takes, setTakes] = useState<LabTakeMeta[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [ssdOk, setSsdOk] = useState(false);
  const [localOk, setLocalOk] = useState(false);
  const [ready, setReady] = useState(false);
  const source = (searchParams.get("source") === "ssd" ? "ssd" : searchParams.get("source") === "local" ? "local" : "public") as LabSource;
  // Fetch helpers read this module value, so set it before any request below.
  setLabSource(source);
  // Drop the other archive's rows in the same turn as the tab change.
  const [shownSource, setShownSource] = useState(source);
  if (shownSource !== source) {
    setShownSource(source);
    setError("");
    setDays([]);
    setTakes([]);
    setLoading(true);
  }

  // Pick the opening tab once. A PC with storage.yaml starts on the private archive.
  useEffect(() => {
    if (ready) return;
    let cancel = false;
    labApi
      .sources()
      .then((body) => {
        if (cancel) return;
        setLocalOk(body.local);
        setSsdOk(Boolean(body.ssd));
        setSearchParams(
          (current) => {
            const requested = current.get("source");
            let next: LabSource = body.default;
            if (requested === "ssd" && body.ssd) next = "ssd";
            if (requested === "public") next = "public";
            if (requested === "local" && body.local) next = "local";
            setLabSource(next);
            if (requested === next) return current;
            const params = new URLSearchParams(current);
            params.set("source", next);
            return params;
          },
          { replace: true }
        );
        setReady(true);
      })
      .catch((err: unknown) => {
        if (!cancel) setError(errorText(err));
      });
    return () => {
      cancel = true;
    };
  }, [ready, setSearchParams]);

  // Day index once the archive is chosen. Picks the newest day when none is in the URL.
  useEffect(() => {
    if (!ready) return;
    let cancel = false;
    setLabSource(source);
    labApi
      .getDays()
      .then((body) => {
        if (cancel) return;
        setDays(body.days);
        setRoot(body.root);
        setAvailable(body.available);
        if (!body.days.length) setLoading(false);
        setSearchParams(
          (current) => {
            if (current.get("day") || !body.days[0]) return current;
            const next = new URLSearchParams(current);
            next.set("day", body.days[0].day);
            return next;
          },
          { replace: true }
        );
      })
      .catch((err: unknown) => {
        if (!cancel) setError(errorText(err));
      });
    return () => {
      cancel = true;
    };
  }, [ready, source, setSearchParams]);

  useEffect(() => {
    // The day list effect fills the URL before this one should ask for takes.
    if (!ready || !selectedDay) return;
    let cancel = false;
    setLoading(true);
    setLabSource(source);
    labApi
      .getTakes(selectedDay)
      .then((body) => {
        if (!cancel) setTakes(body.takes);
      })
      .catch((err: unknown) => {
        if (!cancel) setError(errorText(err));
      })
      .finally(() => {
        if (!cancel) setLoading(false);
      });
    return () => {
      cancel = true;
    };
  }, [ready, selectedDay, source]);

  return (
    <>
      {error ? <p className="lab-error">{error}</p> : null}
          <div className="lab-day-row" role="tablist">
            <button
              type="button"
              className={source === "public" ? "btn btn-primary" : "btn"}
              onClick={() => setSearchParams({ source: "public" })}
            >
              {L.sourcePublic}
            </button>
            {localOk ? (
              <button
                type="button"
                className={source === "local" ? "btn btn-primary" : "btn"}
                onClick={() => setSearchParams({ source: "local" })}
              >
                {L.sourceLocal}{ssdOk && " · Dropbox"}
              </button>
            ) : null}
            {ssdOk && <button type="button" className={source === "ssd" ? "btn btn-primary" : "btn"}
              onClick={() => setSearchParams({ source: "ssd" })}>SSD原本</button>}
          </div>
      {!available ? (
        <section className="card">
          <p>{L.rootMissing}</p>
          <p className="lab-muted">
            {L.rootLabel}: {root}
          </p>
        </section>
      ) : (
        <>

          <div className="lab-day-row" role="tablist">
            {days.map((item) => (
              <button
                key={item.day}
                type="button"
                className={item.day === selectedDay ? "btn btn-primary" : "btn"}
                onClick={() => setSearchParams({ source, day: item.day })}
              >
                {item.day}
                <span className="lab-day-count">{item.take_count}</span>
              </button>
            ))}
          </div>
          {loading ? <p className="lab-muted">{L.loading}</p> : null}
          {!loading && takes.length === 0 ? <p className="lab-muted">{L.noDays}</p> : null}
          {takes.length > 0 ? (
            <div className="card lab-table-wrap">
              <table className="lab-table">
                <thead>
                  <tr>
                    <th>{L.takes}</th>
                    <th>{L.started}</th>
                    <th>{L.duration}</th>
                    <th>{L.samples}</th>
                    <th>{L.stop}</th>
                    <th>{L.notes}</th>
                  </tr>
                </thead>
                <tbody>
                  {takes.map((take) => (
                    <tr key={`${take.side ?? "robot"}-${take.take_id}`}>
                      <td>
                        <Link className="lab-take-link" to={takeHref(selectedDay, take, source)}>
                          {take.take_id}
                        </Link>
                        {take.format_id === "ver002_take_v1" && <span className="lab-badge">Ver_002</span>}
                        {take.recording ? <span className="lab-badge">{L.recording}</span> : null}
                        {take.side === "sim" ? <span className="lab-badge">{L.formatSim}</span> : null}
                        {take.format_id === "core_take_v2" ? <span className="lab-badge">{L.formatV2}</span> : null}
                        {source === "public" && !take.cached ? <span className="lab-badge">{L.notCached}</span> : null}
                        {!take.supported ? <span className="lab-badge">{L.unsupported}</span> : null}
                      </td>
                      <td>{formatWhen(take.started_at)}</td>
                      <td>{formatDuration(take.duration_sec)}</td>
                      <td>
                        {take.side === "sim"
                          ? `${L.policyTitle} ${take.policy_count ?? take.sample_count ?? L.dash}`
                          : (take.sample_count ?? L.dash)}
                        {take.side !== "sim" && take.policy_count != null ? ` / ${L.policyTitle} ${take.policy_count}` : ""}
                      </td>
                      <td>{take.stop_reason || L.dash}</td>
                      <td className="lab-notes">{take.notes || L.dash}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </>
      )}
    </>
  );
}
