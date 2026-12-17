"use client";
import { useQuery } from "@tanstack/react-query";
import {
  createColumnHelper,
  tableFeatures,
  useTable,
} from "@tanstack/react-table";
import dynamic from "next/dynamic";
import { useMemo, useState } from "react";
import { BarChartView } from "@/components/analytics-charts";
import { Button } from "@/components/ui/button";
import { destinations } from "@/components/workspace-shell";
import { api, cityName, type WorkspaceData } from "@/lib/workspace";
const SourceMap = dynamic(
  () => import("@/components/source-map").then((m) => m.SourceMap),
  { ssr: false },
);
type Permit = {
  record_id: string;
  municipality_id: string;
  processed_description: string;
  source_permit_type: string;
  issued_date: string | null;
};
const features = tableFeatures({});
const helper = createColumnHelper<typeof features, Permit>();
const columns = helper.columns([
  helper.accessor("municipality_id", {
    header: "Municipality",
    cell: (c) => cityName(c.getValue()),
  }),
  helper.accessor("processed_description", { header: "Description" }),
  helper.accessor("source_permit_type", { header: "Permit type" }),
  helper.accessor("issued_date", { header: "Issued" }),
]);
const empty: Permit[] = [];
export function PermitExplorer({
  source,
  initialSearch,
}: {
  source: string;
  initialSearch: string;
}) {
  const [search, setSearch] = useState(initialSearch);
  const [offset, setOffset] = useState(0);
  const [sort, setSort] = useState(false);
  const query = useQuery({
    queryKey: ["permit-table", source, search, offset],
    queryFn: () =>
      api<{ items: Permit[]; total: number }>(
        `/api/v1/permits?limit=25&offset=${offset}&query=${encodeURIComponent(search)}${source === "all" ? "" : `&source_id=${encodeURIComponent(source)}`}`,
      ),
  });
  const data = useMemo(
    () =>
      sort
        ? [...(query.data?.items || empty)].sort((a, b) =>
            a.municipality_id.localeCompare(b.municipality_id),
          )
        : query.data?.items || empty,
    [query.data, sort],
  );
  const table = useTable({ features, columns, data });
  return (
    <section className="detail-view">
      <div className="section-number">OBSERVATORY / RECORDS</div>
      <h1>Permit explorer</h1>
      <p>Search the locally ingested permit inventory.</p>
      <label className="detail-search">
        Search descriptions
        <input
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setOffset(0);
          }}
          placeholder="Search permit text"
        />
      </label>
      <div className="table-panel">
        <table>
          <thead>
            {table.getHeaderGroups().map((g) => (
              <tr key={g.id}>
                {g.headers.map((h) => (
                  <th key={h.id}>
                    {h.id === "municipality_id" ? (
                      <button onClick={() => setSort((s) => !s)}>
                        Municipality {sort ? "↓" : "↕"}
                      </button>
                    ) : (
                      <table.FlexRender header={h} />
                    )}
                  </th>
                ))}
              </tr>
            ))}
          </thead>
          <tbody>
            {table.getRowModel().rows.map((row) => (
              <tr key={row.original.record_id}>
                {row.getAllCells().map((cell) => (
                  <td key={cell.id}>
                    <table.FlexRender cell={cell} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {query.isLoading && <p className="chart-empty">Loading permits…</p>}
        {query.isError && <p role="alert">Permit search is unavailable.</p>}
        {query.data?.total === 0 && (
          <p className="chart-empty">No matching permits.</p>
        )}
      </div>
      <div className="table-pagination">
        <Button
          variant="outline"
          size="sm"
          disabled={!offset}
          onClick={() => setOffset(Math.max(0, offset - 25))}
        >
          Previous
        </Button>
        <span>
          {query.data?.total
            ? `${offset + 1}–${Math.min(offset + 25, query.data.total)} of ${query.data.total}`
            : "0 records"}
        </span>
        <Button
          variant="outline"
          size="sm"
          disabled={offset + 25 >= (query.data?.total || 0)}
          onClick={() => setOffset(offset + 25)}
        >
          Next
        </Button>
      </div>
    </section>
  );
}
const docs = [
  "architecture",
  "commands",
  "data-sources",
  "model-training",
  "cross-city-evaluation",
  "human-review",
  "taxonomy",
];
export function WorkspaceDetail({
  view,
  data,
}: {
  view: string;
  data?: WorkspaceData;
}) {
  const item = destinations.find((d) => d.id === view)!;
  const evaluations = data?.active_model?.evaluations || [];
  if (view === "atlas")
    return (
      <section className="detail-view">
        <div className="section-number">OBSERVATORY / GEOGRAPHY</div>
        <h1>Municipality atlas</h1>
        <p>
          Locations show mean coordinates of analyzed permits for each
          municipality.
        </p>
        <div className="visual-card">
          <SourceMap cities={data?.municipalities || []} />
        </div>
      </section>
    );
  return (
    <section className="detail-view">
      <div className="section-number">
        {item.group.toUpperCase()} / WORKSPACE
      </div>
      <h1>{item.label}</h1>
      {["benchmark", "experiments", "models", "registry"].includes(view) && (
        <>
          <p>Results recorded in the active model registry.</p>
          <div className="visual-card">
            {data?.active_model ? (
              <>
                <h3>
                  {data.active_model.id} · {data.active_model.version}
                </h3>
                {evaluations.length ? (
                  <ul className="detail-list">
                    {evaluations.map((e, i) => (
                      <li key={i}>
                        <span>
                          {e.metric} · {e.held_out_municipality || e.split_type}
                        </span>
                        <b>
                          {e.value.toFixed(3)} · n={e.n}
                        </b>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p>No evaluation results recorded.</p>
                )}
              </>
            ) : (
              <p>
                No active model is registered. Training and registration
                commands are available in the documentation.
              </p>
            )}
          </div>
        </>
      )}
      {view === "confidence" && (
        <>
          <p>Distribution of heuristic rule scores for the current dataset.</p>
          <div className="visual-card">
            <BarChartView
              label="Rule confidence"
              labels={(data?.confidence || []).map((c) => c.bucket)}
              values={(data?.confidence || []).map((c) => c.count)}
            />
          </div>
        </>
      )}
      {["terminology", "semantic"].includes(view) && (
        <>
          <p>Observed primary scope assignments from the rule baseline.</p>
          <div className="visual-card">
            <ul className="detail-list">
              {data?.scopes.map((s) => (
                <li key={s.id}>
                  <span>{s.label}</span>
                  <b>{s.count}</b>
                </li>
              ))}
            </ul>
            {!data?.scopes.length && <p>No analyzed descriptions available.</p>}
          </div>
          <p>
            Semantic embeddings and retrieval are available through the training
            workflow.
          </p>
        </>
      )}
      {["errors", "conflicts"].includes(view) && (
        <>
          <p>
            Inspect baseline abstentions and review ambiguous descriptions in
            the classification lab.
          </p>
          <div className="visual-card">
            <h3>{data?.unfamiliar ?? "—"} baseline abstentions</h3>
            <a href="#lab">Open classification lab ↗</a>
          </div>
        </>
      )}
      {view === "entities" && (
        <>
          <p>
            Inspect extracted actions, components and measurements for a
            description.
          </p>
          <a className="detail-action" href="#lab">
            Open classification lab ↗
          </a>
        </>
      )}
      {view === "annotations" && (
        <>
          <p>Approved local studio reviews by date.</p>
          <div className="visual-card">
            {data?.review_activity.length ? (
              <BarChartView
                label="Review activity"
                labels={data.review_activity.map((r) => r.date)}
                values={data.review_activity.map((r) => r.count)}
              />
            ) : (
              <p>No approved local reviews recorded.</p>
            )}
            <a href="#review">Open review studio ↗</a>
          </div>
        </>
      )}
      {view === "runs" && (
        <>
          <p>
            Ingestion runs and checkpoints are managed by the local command
            line.
          </p>
          <div className="visual-card">
            <a href="#sources">Inspect configured data sources ↗</a>
          </div>
        </>
      )}
      {[
        "documentation",
        "settings",
        "runs",
        "benchmark",
        "experiments",
        "models",
        "registry",
        "semantic",
      ].includes(view) && (
        <div className="documentation-links">
          <h3>Reference documentation</h3>
          {docs.map((d) => (
            <a
              key={d}
              href={`https://github.com/ranajahanzaib/construction-scope-normalizer/blob/main/docs/${d}.md`}
              target="_blank"
              rel="noreferrer"
            >
              {d.replaceAll("-", " ")} ↗
            </a>
          ))}
        </div>
      )}
      {view === "settings" && (
        <p>
          Use the workspace header to change the dataset and color theme. Your
          theme preference is saved in this browser.
        </p>
      )}
    </section>
  );
}
