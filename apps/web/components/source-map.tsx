"use client";
import { useEffect, useRef, useState } from "react";
import { feature } from "topojson-client";
import land from "world-atlas/land-110m.json";
import type { FeatureCollection, Point } from "geojson";
import type { WorkspaceData } from "@/lib/workspace";
import { cityName } from "@/lib/workspace";
import type { Map as MapLibreMap } from "maplibre-gl";
const landFeatures = feature(
  land as never,
  land.objects.land as never,
) as unknown as FeatureCollection;
export function SourceMap({
  cities,
}: {
  cities: WorkspaceData["municipalities"];
}) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<MapLibreMap | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [ready, setReady] = useState(false);
  const points: FeatureCollection<Point> = {
    type: "FeatureCollection",
    features: cities
      .filter((c) => c.coordinates)
      .map((c) => ({
        type: "Feature",
        geometry: { type: "Point", coordinates: c.coordinates! },
        properties: { id: c.id, count: c.count },
      })),
  };
  const signature = JSON.stringify(points);
  useEffect(() => {
    let cancelled = false;
    let instance: MapLibreMap | undefined;
    import("maplibre-gl")
      .then((lib) => {
        if (cancelled || !container.current) return;
        try {
          lib.setWorkerUrl(new URL("/map-worker", window.location.href).href);
          instance = new lib.Map({
            container: container.current,
            center: [-98, 39],
            zoom: 2.6,
            attributionControl: false,
            style: {
              version: 8,
              sources: {
                land: { type: "geojson", data: landFeatures },
                cities: { type: "geojson", data: JSON.parse(signature) },
              },
              layers: [
                {
                  id: "water",
                  type: "background",
                  paint: { "background-color": "#183745" },
                },
                {
                  id: "land",
                  type: "fill",
                  source: "land",
                  paint: {
                    "fill-color": "#355969",
                    "fill-outline-color": "#507585",
                  },
                },
                {
                  id: "city-halo",
                  type: "circle",
                  source: "cities",
                  paint: {
                    "circle-radius": 11,
                    "circle-color": "#df9960",
                    "circle-opacity": 0.22,
                  },
                },
                {
                  id: "city",
                  type: "circle",
                  source: "cities",
                  paint: {
                    "circle-radius": 5,
                    "circle-color": "#f0ae74",
                    "circle-stroke-width": 1.5,
                    "circle-stroke-color": "#ffe0ba",
                  },
                },
              ],
            },
          });
          map.current = instance;
          instance.on("load", () => setReady(true));
          instance.on("error", () => setUnavailable(true));
          instance.addControl(
            new lib.NavigationControl({ showCompass: false }),
            "top-right",
          );
          instance.on("click", "city", (event) => {
            const id = event.features?.[0]?.properties?.id;
            if (typeof id === "string") setSelected(id);
          });
          instance.on("mouseenter", "city", () => {
            if (instance) instance.getCanvas().style.cursor = "pointer";
          });
          instance.on("mouseleave", "city", () => {
            if (instance) instance.getCanvas().style.cursor = "";
          });
        } catch {
          setUnavailable(true);
        }
      })
      .catch(() => setUnavailable(true));
    return () => {
      cancelled = true;
      instance?.remove();
      map.current = null;
    };
  }, [signature]);
  return (
    <div className="map-panel">
      <div
        ref={container}
        className="source-map"
        data-ready={ready}
        aria-label="Interactive map of municipality locations"
      />
      {unavailable && (
        <p className="chart-empty">
          Map rendering is unavailable in this browser.
        </p>
      )}
      <div className="map-cities">
        {cities
          .filter((c) => c.coordinates)
          .map((c) => (
            <button
              key={c.id}
              aria-pressed={selected === c.id}
              onClick={() => {
                setSelected(c.id);
                map.current?.flyTo({ center: c.coordinates!, zoom: 5 });
              }}
            >
              {cityName(c.id)} <b>{c.count}</b>
            </button>
          ))}
      </div>
      {selected && (
        <p className="map-selection">
          {cityName(selected)} ·{" "}
          {cities.find((c) => c.id === selected)?.count ?? 0} analyzed permits
        </p>
      )}
      <small className="map-credit">Map geometry · Natural Earth</small>
    </div>
  );
}
