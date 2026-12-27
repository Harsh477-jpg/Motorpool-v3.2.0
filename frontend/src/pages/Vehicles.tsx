import { FileUp, Plus } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useApi, type Branch, type Vehicle } from "../api";
import { km, title } from "../format";
import ImportFile from "../ImportFile";
import { WaitingTag } from "../Proofs";
import { ActivityChip, Load, Page, useCanEdit, useEverything } from "../ui";
import VehicleForm from "./VehicleForm";

export default function Vehicles() {
  const [retired, setRetired] = useState(false);
  const [adding, setAdding] = useState(false);
  const [importing, setImporting] = useState(false);
  const [branch, setBranch] = useState("");
  const { data: all, error, reload } = useApi<Vehicle[]>(`/vehicles?include_retired=${retired}`, 10000);
  const { data: branches } = useApi<Branch[]>("/branches");
  const canEdit = useCanEdit(), everything = useEverything();
  const data = all?.filter((v) => !branch || String(v.branch_id ?? "none") === branch);
  const navigate = useNavigate();
  return (
    <Page title="Vehicles" actions={<>
      {(branches?.length ?? 0) > 1 && <select aria-label="Branch" value={branch} onChange={(e) => setBranch(e.target.value)}><option value="">All branches</option>{branches!.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}<option value="none">No branch</option></select>}
      <label className="check"><input type="checkbox" checked={retired} onChange={(e) => setRetired(e.target.checked)} /> Show retired</label>
      {canEdit && <><button onClick={() => setImporting(true)}><FileUp size={16} aria-hidden />Import</button><button className="primary" onClick={() => setAdding(true)}><Plus size={16} aria-hidden />Add vehicle</button></>}
    </>}>
      <Load error={error} ready={!!data}>
        <div className="table"><table>
          <thead><tr><th>Vehicle</th><th>Plate</th><th>Driver</th><th>Now</th>{everything && <th className="n">Fuel or charge</th>}<th className="n">Odometer</th>{everything && <th className="n">Next service</th>}</tr></thead>
          <tbody>{data?.map((v) => (
            <tr key={v.id}>
              <td><Link to={`/vehicles/${v.id}`}><b>{v.name}</b></Link> {!v.approved && v.status !== "retired" && <WaitingTag />}<small>{v.make} {v.model}, {v.year}</small></td>
              <td>{v.plate}</td><td>{v.driver?.name ?? <span className="muted">None</span>}</td>
              <td>{v.status === "active" ? <ActivityChip value={v.activity} /> : <span className="tag">{v.status === "workshop" ? "In workshop" : title(v.status)}</span>}</td>
              {everything && <td className="n">{v.state.energy_pct === null ? "–" : `${Math.round(v.state.energy_pct)}%`}</td>}<td className="n">{km(v.state.odometer_km)}</td>
              {everything && <td className="n">{v.service_due_in_km > 0 ? `in ${km(v.service_due_in_km)}` : <b className="bad-text">{km(-v.service_due_in_km)} overdue</b>}</td>}
            </tr>
          ))}</tbody>
        </table></div>
        {!data?.length && <p className="muted pad">{all?.length ? "No vehicles in this branch." : "No vehicles yet."}</p>}
      </Load>
      {importing && <ImportFile kind="vehicles" onClose={() => setImporting(false)} onDone={reload} />}
      {adding && <VehicleForm onClose={() => setAdding(false)} onSaved={(v) => navigate(`/vehicles/${v.id}`)} />}
    </Page>
  );
}
