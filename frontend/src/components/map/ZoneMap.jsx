import React, { forwardRef, useEffect, useImperativeHandle, useRef } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';

// Thin Leaflet wrapper shared by search, proximity and the property explorer.
// Tunisia default view. `aerial` switches to satellite imagery.
export const TUNISIA = { center: [34.2, 9.6], zoom: 6 };

const LAYERS = {
  plan: () =>
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap',
    }),
  aerial: () =>
    L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
      maxZoom: 19,
      attribution: 'Imagery &copy; Esri, Maxar, Earthstar Geographics',
    }),
};

const INFRA_ICON = {
  port: '⚓', aeroport: '✈', gare_ferroviaire: '🚆', autoroute: '🛣', gaz: '🔥', telecom_fibre: '📶',
  // zone_services categories (real coordinates)
  bank: '🏦', clinique: '⚕', hospital: '🏥', hotel: '🏨', restaurant: '🍴', poste: '✉', parking: 'P',
  ecole: '🎓', college: '🎓', lycee: '🎓', faculte: '🎓',
};

/**
 * Props:
 *  zones: backend-shaped zones to show as markers
 *  activeId: highlighted zone code
 *  shapes: [{ coords, kind: 'zone'|'lot'|'group', label }]
 *  infra: [{ lat, lng, type, label }] nearby infrastructure markers
 *  onSelect(zone)
 *  aerial: boolean
 *  interactive: boolean
 *  fitKey: any value; when it changes the map frames all zone markers
 */
const ZoneMap = forwardRef(function ZoneMap(
  { zones = [], activeId, shapes = [], infra = [], onSelect, aerial = false, interactive = true, className = '', initial = TUNISIA, fitKey },
  ref
) {
  const el = useRef(null);
  const map = useRef(null);
  const base = useRef(null);
  const markers = useRef(null);
  const shapeLayer = useRef(null);
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;

  useEffect(() => {
    map.current = L.map(el.current, {
      center: initial.center,
      zoom: initial.zoom,
      zoomControl: interactive,
      scrollWheelZoom: interactive,
      dragging: interactive,
      doubleClickZoom: interactive,
      attributionControl: true,
    });
    markers.current = L.layerGroup().addTo(map.current);
    shapeLayer.current = L.layerGroup().addTo(map.current);
    const ro = new ResizeObserver(() => map.current?.invalidateSize());
    ro.observe(el.current);
    return () => {
      ro.disconnect();
      map.current?.remove();
      map.current = null;
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!map.current) return;
    base.current?.remove();
    base.current = (aerial ? LAYERS.aerial() : LAYERS.plan()).addTo(map.current);
  }, [aerial]);

  useEffect(() => {
    if (!markers.current) return;
    markers.current.clearLayers();
    zones
      .filter((z) => z.gps?.lat != null)
      .forEach((z) => {
        const cls = `afi-marker ${z.code_zone === activeId ? 'is-active' : z.zone_devReg === 1 ? 'is-dr' : ''}`;
        const icon = L.divIcon({ className: '', html: `<div class="${cls}">${z.available_lots_count ?? ''}</div>`, iconSize: [34, 34], iconAnchor: [17, 17] });
        L.marker([z.gps.lat, z.gps.long], { icon, title: z.zone_name_fr, keyboard: true })
          .on('click', () => onSelectRef.current?.(z))
          .bindTooltip(z.zone_name_fr, { direction: 'top', offset: [0, -16] })
          .addTo(markers.current);
      });
    infra.forEach((i) => {
      const icon = L.divIcon({ className: '', html: `<div class="infra-marker">${INFRA_ICON[i.type] || '•'}</div>`, iconSize: [26, 26], iconAnchor: [13, 13] });
      L.marker([i.lat, i.lng], { icon, title: i.label }).bindTooltip(i.label, { direction: 'top' }).addTo(markers.current);
    });
  }, [zones, activeId, infra]);

  // When `fitKey` changes (new result set, map shown again), frame all markers.
  useEffect(() => {
    const m = map.current;
    if (!m || fitKey === undefined) return;
    m.invalidateSize();
    const pts = zones.filter((z) => z.gps?.lat != null).map((z) => [z.gps.lat, z.gps.long]);
    if (!pts.length) m.setView(initial.center, initial.zoom, { animate: false });
    else if (pts.length === 1) m.setView(pts[0], 12, { animate: false });
    else m.fitBounds(L.latLngBounds(pts), { padding: [40, 40], maxZoom: 11, animate: false });
  }, [fitKey]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!shapeLayer.current) return;
    shapeLayer.current.clearLayers();
    shapes.forEach((s) => {
      const style =
        s.kind === 'zone'
          ? { color: '#04B4E3', weight: 2, dashArray: '6 6', fillColor: '#04B4E3', fillOpacity: 0.08 }
          : s.kind === 'muted'
          ? { color: '#ffffff', weight: 1, fillColor: '#ffffff', fillOpacity: 0.12 }
          : s.kind === 'available'
          ? { color: '#4ade80', weight: 1.5, fillColor: '#008D36', fillOpacity: 0.35 }
          : { color: '#E94E1B', weight: 3, fillColor: '#E94E1B', fillOpacity: 0.3 };
      const poly = L.polygon(s.coords, { ...style, className: `afi-shape afi-shape-${s.kind}` });
      if (s.label) poly.bindTooltip(s.label, { permanent: s.kind === 'lot' || s.kind === 'group', direction: 'center', className: 'afi-shape-label' });
      if (s.onClick) poly.on('click', s.onClick);
      poly.addTo(shapeLayer.current);
    });
  }, [shapes]);

  useImperativeHandle(ref, () => ({
    get map() {
      return map.current;
    },
    /** Animate the camera; resolves on the real 'moveend' event (no fixed timing). */
    flyTo(latlng, zoom, { duration = 0.85 } = {}) {
      return new Promise((resolve) => {
        const m = map.current;
        if (!m) return resolve();
        const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches || document.visibilityState !== 'visible';
        m.once('moveend', () => resolve());
        if (reduce) m.setView(latlng, zoom, { animate: false });
        else m.flyTo(latlng, zoom, { duration, easeLinearity: 0.5 });
      });
    },
    fitBounds(coords, opts = {}) {
      return new Promise((resolve) => {
        const m = map.current;
        if (!m || !coords?.length) return resolve();
        m.once('moveend', () => resolve());
        const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches || document.visibilityState !== 'visible';
        const o = { padding: [60, 60], duration: 0.85, easeLinearity: 0.5, ...opts };
        if (o.animate === false || reduce) m.fitBounds(L.latLngBounds(coords), { ...o, animate: false });
        else m.flyToBounds(L.latLngBounds(coords), o);
      });
    },
    reset(animate = true) {
      map.current?.setView(initial.center, initial.zoom, { animate });
    },
  }));

  return <div ref={el} className={`relative isolate z-0 h-full w-full ${className}`} />;
});

export default ZoneMap;
