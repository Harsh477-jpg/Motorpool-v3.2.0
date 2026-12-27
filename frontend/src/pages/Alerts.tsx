import { Check } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, useApi, type Alert } from "../api";
import { ago, dateTime } from "../format";
import { Load, Page, SeverityIcon, useCanEdit, useEverything } from "../ui";

export default function Alerts() {
  const everything = useEverything();
  const [all, setAll] = useState(false);
  const [zones, setZones] = useState(true);
  const [failed, setFailed] = useState("");
  const { data, stale, error, reload } = useApi<Alert[]>(`/alerts?open_only=${!all}`, 5000);
  const canEdit = useCanEdit();
  const list = (data ?? stale)?.filter((a) => zones || !a.type.startsWith("geofence"));
  const ack = async (a: Alert) => {
    setFailed("");
    try { await api(`/alerts/${a.id}/acknowledge`, "POST"); } catch (e) { setFailed((e as Error).message); }
    await reload();
  };
  return (
    <Page title="Alerts" actions={<>
      {everything && <label className="check"><input type="checkbox" checked={zones} onChange={(e) => setZones(e.target.checked)} /> Zone entries and exits</label>}
      <label className="check"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Include dealt with</label>
    </>}>
      {failed && <p className="notice bad" role="alert">{failed}</p>}
      <Load error={error} ready={!!list}>
        {list?.length ? <ul className="alerts">{list.map((a) => (
          <li key={a.id}>
            <SeverityIcon value={a.severity} />
            <div className="grow"><b>{a.message}</b><small>{a.vehicle_id ? <><Link to={`/vehicles/${a.vehicle_id}`}>{a.vehicle_name}</Link> · {a.plate}</> : <><Link to="/drivers">{a.driver_name}</Link> · Driver</>} · <span title={dateTime(a.created_at)}>{ago(a.created_at)}</span>{!a.resolved_at && " · Still happening"}</small></div>
            {a.acknowledged_at ? <span className="tag">Dealt with</span> : canEdit && <button onClick={() => ack(a)}><Check size={16} aria-hidden />Mark as dealt with</button>}
          </li>
        ))}</ul> : <p className="card empty">Nothing needs your attention.</p>}
        {data?.length === 200 && <p className="muted pad">Showing the latest 200.</p>}
      </Load>
    </Page>
  );
}
