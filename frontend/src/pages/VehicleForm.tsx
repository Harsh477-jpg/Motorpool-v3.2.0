import { api, useApi, type DriverStats, type Vehicle } from "../api";
import { BranchField, Field, Form, Modal, number, text, useDemo, useEverything } from "../ui";

export default function VehicleForm({ vehicle: v, tracker, onClose, onSaved }: { vehicle?: Vehicle; tracker?: string; onClose: () => void; onSaved: (v: Vehicle) => void }) {
  const { data: drivers, error } = useApi<DriverStats[]>("/drivers");
  const demo = useDemo(), everything = useEverything();
  const save = async (f: FormData) => {
    const later = everything ? {
      service_interval_km: number(f, "service_interval_km"), any_hours: f.get("any_hours") === "on", tyre_min_psi: number(f, "tyre_min_psi"), energy_min_pct: number(f, "energy_min_pct"),
      battery_min_v: number(f, "battery_min_v"), coolant_max_c: number(f, "coolant_max_c"), tank_capacity: number(f, "tank_capacity"),
    } : v ? { // not on this form, so they stay as they are
      service_interval_km: v.service_interval_km, any_hours: v.any_hours, tyre_min_psi: v.tyre_min_psi, energy_min_pct: v.energy_min_pct, battery_min_v: v.battery_min_v, coolant_max_c: v.coolant_max_c, tank_capacity: v.tank_capacity,
    } : {};
    const body = {
      name: text(f, "name"), plate: text(f, "plate"), vin: text(f, "vin"), make: text(f, "make"), model: text(f, "model"), year: number(f, "year"),
      fuel_type: f.get("fuel_type"), status: f.get("status") ?? "active", driver_id: number(f, "driver_id"), speed_limit_kmh: number(f, "speed_limit_kmh"),
      insurance_expiry: text(f, "insurance_expiry"), branch_id: number(f, "branch_id"), tracker_uid: text(f, "tracker_uid"), ...later,
      ...(v ? {} : { odometer_km: number(f, "odometer_km") ?? 0, simulated: f.get("simulated") === "on" }),
    };
    onSaved(await api<Vehicle>(v ? `/vehicles/${v.id}` : "/vehicles", v ? "PUT" : "POST", body));
  };
  return (
    <Modal title={v ? `Edit ${v.name}` : "Add vehicle"} onClose={onClose}>
      {error && <p className="notice bad" role="alert">{error}</p>}
      {/* The driver list must be there before the form is, or saving would clear the driver. */}
      {drivers && (
        <Form submit={v ? "Save changes" : "Add vehicle"} onSubmit={save}>
          <Field label="Name"><input name="name" required maxLength={80} defaultValue={v?.name} placeholder="Delivery 4" /></Field>
          <Field label="Number plate" hint="Such as KA 01 AB 1234"><input name="plate" required minLength={2} maxLength={30} defaultValue={v?.plate} /></Field>
          <Field label="Make"><input name="make" required maxLength={50} defaultValue={v?.make} /></Field>
          <Field label="Model"><input name="model" required maxLength={50} defaultValue={v?.model} /></Field>
          <Field label="Year"><input name="year" type="number" required min={1950} max={new Date().getFullYear() + 1} defaultValue={v?.year ?? new Date().getFullYear()} /></Field>
          <Field label="Fuel"><select name="fuel_type" defaultValue={v?.fuel_type ?? "petrol"}><option value="petrol">Petrol</option><option value="diesel">Diesel</option><option value="cng">CNG</option><option value="electric">Electric</option></select></Field>
          <Field label="Driver" hint="Only drivers whose licence has been approved">
            <select name="driver_id" defaultValue={v?.driver_id ?? ""}><option value="">No driver</option>{drivers.filter((d) => (d.active && d.approved) || d.id === v?.driver_id).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select>
          </Field>
          <Field label="Chassis number (VIN)" hint="17 characters, on the registration certificate. Needed for approval"><input name="vin" maxLength={30} defaultValue={v?.vin ?? ""} /></Field>
          <Field label="Speed limit, km/h" hint="Going over this raises an alert"><input name="speed_limit_kmh" type="number" required min={10} max={200} defaultValue={v?.speed_limit_kmh ?? 80} /></Field>
          {everything && <Field label="Service every, km"><input name="service_interval_km" type="number" required min={500} max={100000} defaultValue={v?.service_interval_km ?? 10000} /></Field>}
          <Field label="Insurance expires"><input name="insurance_expiry" type="date" defaultValue={v?.insurance_expiry ?? ""} /></Field>
          {everything && <Field label="Tank or battery size (optional)" hint="Litres, kg or kWh. A bill for more is refused"><input name="tank_capacity" type="number" min={1} max={2000} step="any" defaultValue={v?.tank_capacity ?? ""} /></Field>}
          <BranchField value={v?.branch_id} />
          <Field label="Tracker IMEI (optional)" hint="For a real tracker that reports through Traccar"><input name="tracker_uid" maxLength={40} pattern="[A-Za-z0-9_\-]*" defaultValue={v?.tracker_uid ?? tracker ?? ""} /></Field>
          {v ? (
            <Field label="Status"><select name="status" defaultValue={v.status}><option value="active">Active</option><option value="workshop">In workshop</option><option value="retired">Retired</option></select></Field>
          ) : (
            <>
              <Field label="Odometer now, km"><input name="odometer_km" type="number" min={0} max={3000000} step="any" defaultValue={0} /></Field>
              {demo && <label className="check wide"><input type="checkbox" name="simulated" /> Simulate this vehicle, for trying things out without a tracker</label>}
            </>
          )}
          {everything && <>
            <h3 className="wide">Raise an alert when</h3>
            <Field label="Tyre pressure is below, psi" hint="Cars about 26, heavy trucks about 90. Check the vehicle's handbook"><input name="tyre_min_psi" type="number" required min={5} max={180} step="any" defaultValue={v?.tyre_min_psi ?? 26} /></Field>
            <Field label="Fuel or charge is below, %"><input name="energy_min_pct" type="number" required min={0} max={90} step="any" defaultValue={v?.energy_min_pct ?? 15} /></Field>
            <Field label="Battery is below, volts" hint="11.8 for a 12 V battery, 23.6 for the 24 V of most trucks"><input name="battery_min_v" type="number" required min={5} max={30} step="any" defaultValue={v?.battery_min_v ?? 11.8} /></Field>
            <Field label="Coolant is above, °C"><input name="coolant_max_c" type="number" required min={60} max={180} step="any" defaultValue={v?.coolant_max_c ?? 112} /></Field>
            <label className="check wide"><input type="checkbox" name="any_hours" defaultChecked={v?.any_hours} /> May be driven at any time, so never alert for driving outside working hours</label>
          </>}
        </Form>
      )}
    </Modal>
  );
}
