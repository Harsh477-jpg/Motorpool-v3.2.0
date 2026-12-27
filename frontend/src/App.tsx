import { BadgeCheck, Bell, CarFront, ChartColumn, FileText, Fuel as FuelIcon, LogOut, Map as MapIcon, MapPinned, Route as RouteIcon, Settings as Gear, Users, Wrench } from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { api, useApi, type Config, type Summary, type User } from "./api";
import { setTimeZone } from "./format";
import Activity from "./pages/Activity";
import Alerts from "./pages/Alerts";
import Approvals from "./pages/Approvals";
import Documents from "./pages/Documents";
import Drivers from "./pages/Drivers";
import Fuel from "./pages/Fuel";
import Live from "./pages/Live";
import Login from "./pages/Login";
import Maintenance from "./pages/Maintenance";
import Reports from "./pages/Reports";
import Reset from "./pages/Reset";
import Settings from "./pages/Settings";
import Setup from "./pages/Setup";
import Track from "./pages/Track";
import Trips from "./pages/Trips";
import VehiclePage from "./pages/Vehicle";
import Vehicles from "./pages/Vehicles";
import Zones from "./pages/Zones";
import { pushSupported, switchOff } from "./push";
import { ConfigContext, UserContext } from "./ui";

const NAV = [
  ["/", "Live map", MapIcon], ["/vehicles", "Vehicles", CarFront], ["/trips", "Trips", RouteIcon], ["/alerts", "Alerts", Bell], ["/zones", "Zones", MapPinned], ["/approvals", "Approvals", BadgeCheck],
  ["/drivers", "Drivers", Users], ["/maintenance", "Maintenance", Wrench], ["/fuel", "Fuel", FuelIcon], ["/documents", "Documents", FileText], ["/reports", "Reports", ChartColumn], ["/settings", "Settings", Gear],
] as const;

/** Pages that the launch version leaves out. */
const LATER = ["/zones", "/maintenance", "/fuel", "/reports"];

export default function App() {
  const [user, setUser] = useState<User | null | undefined>();
  const [config, setConfig] = useState<Config>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const { pathname } = useLocation();

  useEffect(() => {
    const out = (e: Event) => { setNotice((e as CustomEvent<string>).detail || ""); setUser(null); };
    window.addEventListener("signed-out", out);
    api<Config>("/config")
      .then((c) => {
        setTimeZone(c.timezone);
        setConfig(c);
        return api<User>("/me").then(setUser, (e) => { if (e.status !== 401) throw e; });
      })
      .catch((e) => setError(e.message));
    return () => window.removeEventListener("signed-out", out);
  }, []);

  if (pathname === "/track") return <Track />;
  if (error) return <div className="center"><p className="notice bad" role="alert">{error}. Check that the API is running, then reload this page.</p></div>;
  if (user === undefined || !config) return <div className="center muted" role="status">Loading…</div>;
  if (pathname === "/reset") return <Reset onDone={() => setUser(null)} />;
  if (user === null) return <Login config={config} notice={notice} onDone={(u) => { setNotice(""); setConfig({ ...config, needs_first_admin: false }); setUser(u); }} />;
  const signOut = async () => {
    // Alerts must not keep arriving on a device its owner has signed out of.
    if (pushSupported()) await switchOff().catch(() => {});
    await api("/logout", "POST").catch(() => {});
    setUser(null);
  };
  return (
    <ConfigContext value={config}><UserContext value={user}>
      <div className="shell">
        <Nav onOut={signOut} user={user} demo={config.demo} everything={config.all_features} must={config.admin_two_step && user.role === "admin" && !user.two_step} />
        <Routes>
          <Route path="/" element={<Live />} />
          <Route path="/vehicles" element={<Vehicles />} />
          <Route path="/vehicles/:id" element={<VehiclePage />} />
          <Route path="/trips" element={<Trips />} />
          <Route path="/alerts" element={<Alerts />} />
          {user.role !== "viewer" && <Route path="/approvals" element={<Approvals />} />}
          <Route path="/drivers" element={<Drivers />} />
          <Route path="/documents" element={<Documents />} />
          {config.all_features && <><Route path="/zones" element={<Zones />} /><Route path="/maintenance" element={<Maintenance />} /><Route path="/fuel" element={<Fuel />} /><Route path="/reports" element={<Reports />} /></>}
          <Route path="/settings" element={<Settings onUser={setUser} />} />
          {user.role === "admin" && <><Route path="/setup" element={<Setup />} /><Route path="/activity" element={<Activity />} /></>}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </div>
    </UserContext></ConfigContext>
  );
}

function Nav({ user, onOut, demo, everything, must }: { user: User; onOut: () => void; demo: boolean; everything: boolean; must: boolean }) {
  const { data } = useApi<Summary>("/summary", 10000);
  return (
    <nav className="nav" aria-label="Main">
      <div className="brand"><img src="/icon.svg" alt="" width={26} height={26} /><span>Motorpool</span>{demo && <span className="tag">Demo</span>}</div>
      {must && <NavLink className="must" to="/settings">Switch on two-step sign-in to make changes</NavLink>}
      <div className="links">
        {NAV.filter(([to]) => (to !== "/approvals" || user.role !== "viewer") && (everything || !LATER.includes(to))).map(([to, label, Icon]) => (
          <NavLink key={to} to={to} end={to === "/"}>
            <Icon size={18} aria-hidden /><span>{label}</span>
            {to === "/approvals" && !!data?.waiting && <b className="count" aria-label={`${data.waiting} waiting`}>{data.waiting}</b>}
            {to === "/alerts" && !!data?.open_alerts && <b className="count" aria-label={`${data.open_alerts} open`}>{data.open_alerts}</b>}
          </NavLink>
        ))}
      </div>
      <div className="me"><div><b>{user.name}</b><small>{user.role}</small></div><button className="icon" onClick={onOut} aria-label="Sign out" title="Sign out"><LogOut size={18} /></button></div>
    </nav>
  );
}
