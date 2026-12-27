import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useMemo, type ReactNode } from "react";
import { Circle, MapContainer, Marker, TileLayer, Tooltip, useMap } from "react-leaflet";
import type { Vehicle, Zone } from "./api";
import { title } from "./format";

const TILES = import.meta.env.VITE_TILE_URL || "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const CREDIT = import.meta.env.VITE_TILE_ATTRIBUTION || '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

export function BaseMap({ children, className = "map" }: { children: ReactNode; className?: string }) {
  return (
    <MapContainer center={[12.965, 77.62]} zoom={13} className={className} zoomControl={false}>
      <TileLayer url={TILES} attribution={CREDIT} maxZoom={19} />
      <ZoomButtons />
      {children}
    </MapContainer>
  );
}

function ZoomButtons() {
  const map = useMap();
  useEffect(() => {
    const control = L.control.zoom({ position: "bottomright" }).addTo(map);
    return () => { control.remove(); };
  }, [map]);
  return null;
}

/** Frames the points once per `id`, so later position updates do not fight with the person panning. */
export function FitOnce({ points, id = "all" }: { points: [number, number][]; id?: string | number }) {
  const map = useMap();
  const ready = points.length > 0;
  useEffect(() => {
    if (ready) map.fitBounds(L.latLngBounds(points), { padding: [48, 48], maxZoom: 15, animate: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, ready, id]);
  return null;
}

export function Follow({ lat, lng }: { lat: number; lng: number }) {
  const map = useMap();
  useEffect(() => { map.panTo([lat, lng], { animate: true, duration: 1 }); }, [map, lat, lng]);
  return null;
}

const GLYPH = {
  moving: '<path d="M14 5l6 16-6-3.500L8 21z"/>',
  idling: '<path d="M10 9h3v10h-3zM15 9h3v10h-3z"/>',
  parked: '<path fill-rule="evenodd" d="M10 8h5a4 4 0 010 8h-2v4h-3zM13 10.500v3h1.800a1.500 1.500 0 000-3z"/>',
  offline: '<path d="M9 11l2-2 3 3 3-3 2 2-3 3 3 3-2 2-3-3-3 3-2-2 3-3z"/>',
};

export function VehicleMarker({ v, selected, onClick, label }: { v: Vehicle; selected?: boolean; onClick?: () => void; label?: boolean }) {
  const turn = v.activity === "moving" ? Math.round(v.state.heading / 5) * 5 : 0;
  const icon = useMemo(() => L.divIcon({
    className: `pin ${v.activity} ${selected ? "selected" : ""}`,
    iconSize: [28, 28],
    html: `<svg viewBox="0 0 28 28" aria-hidden="true"><circle cx="14" cy="14" r="13"/><g transform="rotate(${turn} 14 14)">${GLYPH[v.activity]}</g></svg>`,
  }), [v.activity, turn, selected]);
  if (v.state.lat === null || v.state.lng === null) return null;
  return (
    <Marker position={[v.state.lat, v.state.lng]} icon={icon} title={v.name} alt={`${v.name}, ${v.activity}`} zIndexOffset={selected ? 1000 : 0} eventHandlers={{ click: () => onClick?.() }}>
      <Tooltip key={String(label)} direction="top" offset={[0, -14]} permanent={label}>
        <b>{v.name}</b> {v.activity === "moving" ? `${Math.round(v.state.speed_kmh)} km/h` : title(v.activity)}
      </Tooltip>
    </Marker>
  );
}

export function ZoneCircles({ zones, selected }: { zones: Zone[]; selected?: number }) {
  return zones.map((z) => (
    <Circle key={z.id} center={[z.lat, z.lng]} radius={z.radius_m} pathOptions={{ color: "#6a4ce2", weight: z.id === selected ? 3 : 1.5, fillOpacity: z.id === selected ? 0.18 : 0.08 }}>
      <Tooltip>{z.name}</Tooltip>
    </Circle>
  ));
}
