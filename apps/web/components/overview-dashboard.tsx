"use client";
import {
  Activity,
  Building2,
  FileText,
  Layers3,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import dynamic from "next/dynamic";
import { BuildingCutaway } from "@/components/building-cutaway";
import { BarChartView, SankeyChart } from "@/components/analytics-charts";
import { cityName, type WorkspaceData } from "@/lib/workspace";
const SourceMap = dynamic(
  () => import("@/components/source-map").then((m) => m.SourceMap),
  { ssr: false, loading: () => <p className="chart-empty">Loading map…</p> },
);
export function OverviewDashboard({
  data,
  loading,
  error,
}: {
  data?: WorkspaceData;
  loading: boolean;
  error: boolean;
}) {
  const metrics = [
    {
      label: "Municipalities",
      value: data?.municipalities.length,
      icon: Building2,
      note: "Indexed in selection",
    },
    {
      label: "Descriptions",
      value: data?.described,
      icon: FileText,
      note: "Local permit descriptions",
    },
    {
      label: "Scope categories",
      value: data?.taxonomy_count,
      icon: Layers3,
      note: `Taxonomy ${data?.taxonomy_version || "—"}`,
    },
    {
      label: "Classified",
      value: data?.classified,
      icon: ShieldCheck,
      note: "Rule baseline, analyzed records",
    },
    {
      label: "Unfamiliar",
      value: data?.unfamiliar,
      icon: Sparkles,
      note: "Baseline abstentions",
    },
    {
      label: "Active model",
      value: data?.active_model?.version || "None",
      icon: Activity,
      note: "Registry status",
    },
  ];
  const evaluations =
    data?.active_model?.evaluations.filter(
      (e) =>
        ["city_held_out", "leave-one-municipality-out"].includes(
          e.split_type,
        ) &&
        e.metric === "macro_f1" &&
        e.held_out_municipality,
    ) || [];
  return (
    <div className="dashboard">
      <div className="dashboard-kicker">
        <span className="kicker-line" /> CONSTRUCTION OBSERVATORY{" "}
        <span>WORKSPACE / 01</span>
      </div>
      <div className="dashboard-hero">
        <div className="hero-copy">
          <div className="hero-index">
            FIELD ATLAS <span> / </span> 001
          </div>
          <h1>
            One construction
            <br />
            language<span>.</span>
          </h1>
          <p>
            Explore how municipalities describe construction, discover shared
            work patterns and measure how well models interpret unfamiliar
            cities.
          </p>
          <div className="hero-actions">
            <a href="#permits">
              Explore permits <span>↗</span>
            </a>
            <a href="#lab">
              Classification lab <span>↗</span>
            </a>
          </div>
        </div>
        <BuildingCutaway />
      </div>
      {error && (
        <p className="workspace-alert" role="alert">
          Workspace data is unavailable. Check the API connection.
        </p>
      )}
      <div className="dashboard-metrics">
        {metrics.map((m) => (
          <div className="dashboard-metric" key={m.label}>
            <div>
              <span>{m.label}</span>
              <m.icon size={17} />
            </div>
            <strong>
              {loading
                ? "—"
                : typeof m.value === "number"
                  ? m.value.toLocaleString()
                  : (m.value ?? "—")}
            </strong>
            <small>{m.note}</small>
          </div>
        ))}
      </div>
      <div className="dashboard-section-title">
        <div>
          <span className="section-number">01 / ANALYSIS</span>
          <h2>Municipal scope patterns</h2>
        </div>
        <span className="data-badge">
          {data
            ? `${data.analyzed.toLocaleString()} / ${data.total.toLocaleString()} records analyzed`
            : "Awaiting data"}
        </span>
      </div>
      {data && data.total > data.limit && (
        <p className="chart-note">
          Charts use the first {data.limit.toLocaleString()} records ordered by
          record ID.
        </p>
      )}
      {data && (
        <>
          <div className="dashboard-grid">
            <article className="visual-card wide">
              <div className="card-heading">
                <div>
                  <span>FLOW / D3</span>
                  <h3>Municipalities to scope</h3>
                </div>
                <b>01</b>
              </div>
              <p>Primary scope assignments for the most common categories.</p>
              <SankeyChart data={data} />
            </article>
            <article className="visual-card">
              <div className="card-heading">
                <div>
                  <span>DISTRIBUTION / ECHARTS</span>
                  <h3>Scope distribution</h3>
                </div>
                <b>02</b>
              </div>
              <BarChartView
                label="Most common primary scopes"
                labels={data.scopes.slice(0, 7).map((s) => s.label)}
                values={data.scopes.slice(0, 7).map((s) => s.count)}
              />
            </article>
            <article className="visual-card">
              <div className="card-heading">
                <div>
                  <span>GEOGRAPHY / MAP</span>
                  <h3>Source map</h3>
                </div>
                <b>03</b>
              </div>
              <p>Mean coordinates of analyzed permits by municipality.</p>
              <SourceMap cities={data.municipalities} />
            </article>
            <article className="visual-card">
              <div className="card-heading">
                <div>
                  <span>BASELINE / ECHARTS</span>
                  <h3>Confidence distribution</h3>
                </div>
                <b>04</b>
              </div>
              <p>Heuristic scores in intervals of 0.1.</p>
              <BarChartView
                label="Rule baseline confidence distribution"
                labels={data.confidence.map((c) => c.bucket)}
                values={data.confidence.map((c) => c.count)}
              />
            </article>
            <article className="visual-card">
              <div className="card-heading">
                <div>
                  <span>RESEARCH / EVALUATION</span>
                  <h3>Cross-city generalization</h3>
                </div>
                <b>05</b>
              </div>
              {evaluations.length ? (
                <BarChartView
                  label="Held-out city macro F1"
                  labels={evaluations.map((e) =>
                    cityName(e.held_out_municipality!),
                  )}
                  values={evaluations.map((e) => e.value)}
                />
              ) : (
                <div className="chart-empty">
                  No held-out city macro F1 results in the active registry
                  model.
                </div>
              )}
            </article>
            <article className="visual-card">
              <div className="card-heading">
                <div>
                  <span>REVIEW / ACTIVITY</span>
                  <h3>Review timeline</h3>
                </div>
                <b>06</b>
              </div>
              {data.review_activity.length ? (
                <BarChartView
                  label="Approved local reviews by date"
                  labels={data.review_activity.map((r) => r.date)}
                  values={data.review_activity.map((r) => r.count)}
                />
              ) : (
                <div className="chart-empty">
                  No approved local studio reviews recorded.
                </div>
              )}
            </article>
          </div>
          <div className="dashboard-footnote">
            Unfamiliar terminology is represented by baseline abstentions.
            Scores are heuristic and unreviewed.
          </div>
        </>
      )}
    </div>
  );
}
