"use client";
import { useEffect, useMemo, useRef } from "react";
import {
  sankey,
  sankeyLinkHorizontal,
  type SankeyNodeMinimal,
  type SankeyLinkMinimal,
} from "d3-sankey";
import * as echarts from "echarts/core";
import { BarChart } from "echarts/charts";
import { GridComponent, TooltipComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { cityName, type WorkspaceData } from "@/lib/workspace";
echarts.use([BarChart, GridComponent, TooltipComponent, CanvasRenderer]);

type Node = { id: string; label: string; side: number } & SankeyNodeMinimal<
  Node,
  Link
>;
type Link = { value: number } & SankeyLinkMinimal<Node, Link>;
export function SankeyChart({ data }: { data: WorkspaceData }) {
  const graph = useMemo(() => {
    const cities = data.municipalities.slice(0, 8),
      scopes = data.scopes.slice(0, 7);
    const cityIds = new Set(cities.map((c) => c.id)),
      scopeIds = new Set(scopes.map((s) => s.id));
    const nodes: Node[] = [
      ...cities.map((c) => ({
        id: `c:${c.id}`,
        label: cityName(c.id),
        side: 0,
      })),
      ...scopes.map((s) => ({ id: `s:${s.id}`, label: s.label, side: 1 })),
    ];
    const links: Link[] = data.links
      .filter((l) => cityIds.has(l.city) && scopeIds.has(l.scope))
      .map((l) => ({
        source: `c:${l.city}`,
        target: `s:${l.scope}`,
        value: l.count,
      }));
    if (!links.length) return null;
    const used = new Set(links.flatMap((l) => [l.source, l.target]));
    return sankey<Node, Link>()
      .nodeId((n) => n.id)
      .nodeWidth(8)
      .nodePadding(13)
      .extent([
        [110, 12],
        [465, 214],
      ])({ nodes: nodes.filter((n) => used.has(n.id)), links });
  }, [data]);
  if (!graph)
    return <div className="chart-empty">No classified permits available.</div>;
  const path = sankeyLinkHorizontal<Node, Link>();
  return (
    <div className="sankey-wrap">
      <svg
        viewBox="0 0 680 228"
        role="img"
        aria-label="Flows from municipalities to the most common primary scopes"
      >
        <g fill="none" stroke="#398b9d" strokeOpacity=".34">
          {graph.links.map((l, i) => (
            <path
              key={i}
              d={path(l) || ""}
              strokeWidth={Math.max(1, l.width || 0)}
            >
              <title>{`${(l.source as Node).label} to ${(l.target as Node).label}: ${l.value}`}</title>
            </path>
          ))}
        </g>
        {graph.nodes.map((n) => (
          <g key={n.id}>
            <rect
              x={n.x0}
              y={n.y0}
              width={(n.x1 || 0) - (n.x0 || 0)}
              height={Math.max(1, (n.y1 || 0) - (n.y0 || 0))}
              rx="2"
              fill={n.side ? "#bd784b" : "#237e8e"}
            />
            <text
              x={n.side ? (n.x1 || 0) + 6 : (n.x0 || 0) - 6}
              y={((n.y0 || 0) + (n.y1 || 0)) / 2}
              dominantBaseline="middle"
              textAnchor={n.side ? "start" : "end"}
              className="chart-label"
            >
              {n.label}
            </text>
          </g>
        ))}
      </svg>
    </div>
  );
}
export function BarChartView({
  labels,
  values,
  label,
}: {
  labels: string[];
  values: number[];
  label: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const signature = JSON.stringify([labels, values]);
  useEffect(() => {
    if (!ref.current) return;
    const chart = echarts.init(ref.current, undefined, { renderer: "canvas" });
    const [names, counts] = JSON.parse(signature) as [string[], number[]];
    const horizontal = names.some((name) => name.length > 12);
    const category = {
      type: "category" as const,
      data: names,
      inverse: horizontal,
      axisLabel: {
        color: "#82969d",
        fontSize: 10,
        interval: 0,
        overflow: "truncate" as const,
        width: horizontal ? 125 : 65,
      },
      axisLine: { lineStyle: { color: "#69828a" } },
    };
    const numeric = {
      type: "value" as const,
      axisLabel: { color: "#82969d" },
      splitLine: { lineStyle: { color: "rgba(120,150,160,.17)" } },
    };
    chart.setOption({
      animation: !window.matchMedia("(prefers-reduced-motion: reduce)").matches,
      grid: { left: 12, right: 18, top: 12, bottom: 24, containLabel: true },
      tooltip: { trigger: "axis" },
      xAxis: horizontal ? numeric : category,
      yAxis: horizontal ? category : numeric,
      series: [
        {
          type: "bar",
          data: counts,
          barMaxWidth: 28,
          itemStyle: { color: "#358b99", borderRadius: 3 },
        },
      ],
    });
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(ref.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [signature]);
  return (
    <>
      <div ref={ref} className="bar-chart" role="img" aria-label={label} />
      <details className="chart-data">
        <summary>View chart data</summary>
        <ul>
          {labels.map((name, i) => (
            <li key={`${name}-${i}`}>
              {name} <b>{values[i]}</b>
            </li>
          ))}
        </ul>
      </details>
    </>
  );
}
