import { useState } from "react";
import { api, useApi } from "../api";
import { dateTime } from "../format";
import { Load, Page } from "../ui";

type Event = { id: number; at: string; user_name: string; action: string; kind: string; name: string; detail: string };

export default function Activity() {
  const { data, error } = useApi<Event[]>("/activity");
  const [older, setOlder] = useState<Event[]>([]);
  const [end, setEnd] = useState(false);
  const [failed, setFailed] = useState("");
  const rows = [...(data ?? []), ...older];
  const more = async () => {
    setFailed("");
    try {
      const next = await api<Event[]>(`/activity?before=${rows.at(-1)!.id}`);
      setOlder([...older, ...next]);
      setEnd(next.length < 50);
    } catch (e) { setFailed((e as Error).message); }
  };
  return (
    <Page title="Activity">
      <p className="muted">Who signed in, and who added, changed or deleted what. Kept for a year.</p>
      <Load error={error ?? (failed || undefined)} ready={!!data}>
        {rows.length ? <div className="table"><table>
          <thead><tr><th>When</th><th>Who</th><th>What</th></tr></thead>
          <tbody>{rows.map((e) => <tr key={e.id}><td className="nowrap">{dateTime(e.at)}</td><td>{e.user_name}</td><td>{e.action} {e.kind} {e.name && <b>{e.name}</b>}{e.detail && (e.kind ? <small>{e.detail}</small> : `: ${e.detail}`)}</td></tr>)}</tbody>
        </table>{!end && rows.length >= 50 && <button className="more" onClick={more}>Show older</button>}</div> : <p className="empty">Nothing yet.</p>}
      </Load>
    </Page>
  );
}
