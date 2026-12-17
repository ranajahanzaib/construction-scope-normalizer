"use client";
import {
  ArrowUpRight,
  Layers3,
  ShieldAlert,
  Sparkles,
  Workflow,
} from "lucide-react";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { WorkspaceShell, validView } from "@/components/workspace-shell";
import { OverviewDashboard } from "@/components/overview-dashboard";
import { PermitExplorer, WorkspaceDetail } from "@/components/workspace-views";
import { api, type WorkspaceData } from "@/lib/workspace";
const API = process.env.NEXT_PUBLIC_API_URL || "";
type Overview = {
  record_count: number;
  municipality_count: number;
  description_coverage: number | null;
  data_status: string;
  taxonomy_version: string;
  model_status: string;
};
type Permit = {
  record_id: string;
  municipality_id: string;
  source_id: string;
  source_url: string;
  processed_description: string;
  issued_date: string | null;
  source_permit_type: string;
  source_work_type: string;
};
type Taxonomy = {
  taxonomy_version: string;
  scopes: {
    id: string;
    label: string;
    parent: string;
    lifecycle: string;
    status?: "active" | "deprecated";
  }[];
  lifecycle: string[];
  trades: string[];
  building_use: string[];
};
type Review = {
  annotation_id: string;
  reviewer_id: string;
  annotation_status: string;
  primary_scope: string | null;
  created_at: string;
};
type Result = {
  primary_scope: { scope_id: string; label: string };
  secondary_scopes: {
    scope_id: string;
    label: string;
    matched_terms: string[];
  }[];
  construction_lifecycle: string;
  confidence_score: number;
  novelty_score: number;
  abstained: boolean;
  review_status: string;
  evidence_terms: string[];
  extracted_entities: { type: string; text: string; status: string }[];
  method?: string;
  lifecycle_scope_conflict?: boolean | null;
};
export default function Home() {
  const [view, setView] = useState("overview"),
    [source, setSource] = useState("all"),
    [model, setModel] = useState("rules"),
    [permitSearch, setPermitSearch] = useState(""),
    [taxonomySearch, setTaxonomySearch] = useState(""),
    [permits, setPermits] = useState<Permit[]>([]),
    [taxonomy, setTaxonomy] = useState<Taxonomy | null>(null),
    [selectedId, setSelectedId] = useState(""),
    [reviewer, setReviewer] = useState(""),
    [scopeId, setScopeId] = useState(""),
    [secondaryScopes, setSecondaryScopes] = useState<string[]>([]),
    [selectedTrades, setSelectedTrades] = useState<string[]>([]),
    [lifecycle, setLifecycle] = useState(""),
    [buildingUse, setBuildingUse] = useState(""),
    [reviewHistory, setReviewHistory] = useState<Review[]>([]),
    [reviewNotes, setReviewNotes] = useState(""),
    [insufficient, setInsufficient] = useState(false),
    [reviewMessage, setReviewMessage] = useState(""),
    [reviewBusy, setReviewBusy] = useState(false),
    [overview, setOverview] = useState<Overview | null>(null),
    [description, setDescription] = useState(
      "Interior alteration of existing dwelling with new kitchen and bathroom finishes.",
    ),
    [result, setResult] = useState<Result | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const workspace = useQuery({
    queryKey: ["workspace", source],
    queryFn: () =>
      api<WorkspaceData>(
        `/api/v1/workspace${source === "all" ? "" : `?source_id=${encodeURIComponent(source)}`}`,
      ),
  });
  function changeSource(value: string) {
    setSource(value);
    const url = new URL(window.location.href);
    if (value === "all") url.searchParams.delete("source");
    else url.searchParams.set("source", value);
    window.history.replaceState(null, "", url);
  }
  function selectPermit(id: string) {
    setSelectedId(id);
    setScopeId("");
    setSecondaryScopes([]);
    setSelectedTrades([]);
    setLifecycle("");
    setBuildingUse("");
    setInsufficient(false);
    setReviewNotes("");
    setReviewMessage("");
  }
  async function loadPermits(query = "") {
    try {
      const r = await fetch(
        `${API}/api/v1/permits?limit=50&query=${encodeURIComponent(query)}${source === "all" ? "" : `&source_id=${encodeURIComponent(source)}`}`,
      );
      if (!r.ok) throw new Error("Could not load ingested permits");
      const data = await r.json();
      setPermits(data.items);
      if (
        data.items.length &&
        !data.items.some((p: Permit) => p.record_id === selectedId)
      )
        selectPermit(data.items[0].record_id);
    } catch (e) {
      setReviewMessage(
        e instanceof Error ? e.message : "Could not load permits",
      );
    }
  }
  async function saveReview(status: "draft" | "approved") {
    if (!selectedId) return;
    setReviewBusy(true);
    setReviewMessage("");
    try {
      const r = await fetch(`${API}/api/v1/reviews`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          record_id: selectedId,
          reviewer_id: reviewer,
          primary_scope: insufficient ? null : scopeId,
          secondary_scopes: secondaryScopes,
          trades: selectedTrades,
          construction_lifecycle: insufficient ? null : lifecycle || null,
          building_use: insufficient ? null : buildingUse || null,
          evidence_spans: [],
          reviewer_notes: reviewNotes,
          insufficient_information: insufficient,
          annotation_status: status,
        }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || "Could not save annotation");
      setReviewMessage(
        status === "approved"
          ? "Annotation approved and added to immutable history."
          : "Draft saved to annotation history.",
      );
      const h = await fetch(
        `${API}/api/v1/permits/${encodeURIComponent(selectedId)}/reviews`,
      );
      if (h.ok) setReviewHistory((await h.json()).items);
    } catch (e) {
      setReviewMessage(
        e instanceof Error ? e.message : "Could not save annotation",
      );
    } finally {
      setReviewBusy(false);
    }
  }
  useEffect(() => {
    fetch(`${API}/api/v1/overview`)
      .then((r) => r.json())
      .then(setOverview)
      .catch(() =>
        setError("API unavailable. Start the local API with `make api`."),
      );
    fetch(`${API}/api/v1/taxonomy`)
      .then((r) => r.json())
      .then(setTaxonomy)
      .catch(() => {});
  }, []);
  useEffect(() => {
    let cancelled = false;
    api<{ items: Permit[] }>(
      `/api/v1/permits?limit=50${source === "all" ? "" : `&source_id=${encodeURIComponent(source)}`}`,
    )
      .then((data) => {
        if (cancelled) return;
        setPermits(data.items);
        setSelectedId(data.items[0]?.record_id || "");
      })
      .catch(() => {
        if (!cancelled) setPermits([]);
      });
    return () => {
      cancelled = true;
    };
  }, [source]);
  useEffect(() => {
    if (selectedId)
      fetch(`${API}/api/v1/permits/${encodeURIComponent(selectedId)}/reviews`)
        .then((r) => r.json())
        .then((data) => setReviewHistory(data.items))
        .catch(() => setReviewHistory([]));
  }, [selectedId]);
  useEffect(() => {
    const update = () => {
      setView(validView(window.location.hash));
      window.scrollTo({ top: 0, behavior: "instant" });
    };
    const frame = window.requestAnimationFrame(() => {
      update();
      const selectedSource = new URL(window.location.href).searchParams.get(
        "source",
      );
      if (selectedSource) setSource(selectedSource);
    });
    window.addEventListener("hashchange", update);
    const syncTheme = (e: StorageEvent) => {
      if (e.key !== "color-scheme") return;
      const meta = document.querySelector(
        'meta[name="color-scheme"]',
      ) as HTMLMetaElement | null;
      if (meta)
        meta.content =
          e.newValue === "light" || e.newValue === "dark"
            ? e.newValue
            : "light dark";
    };
    window.addEventListener("storage", syncTheme);
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener("hashchange", update);
      window.removeEventListener("storage", syncTheme);
    };
  }, []);
  async function classify() {
    setBusy(true);
    setError("");
    try {
      const r = await fetch(`${API}/api/v1/classify`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ description, model_id: model }),
      });
      if (!r.ok)
        throw new Error((await r.json()).detail || "Classification failed");
      setResult(await r.json());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Request failed");
    } finally {
      setBusy(false);
    }
  }
  return (
    <WorkspaceShell
      view={view}
      source={source}
      setSource={changeSource}
      model={model}
      setModel={(value) => {
        setModel(value);
        setResult(null);
      }}
      data={workspace.data}
      taxonomyScopes={taxonomy?.scopes || []}
      onScope={setTaxonomySearch}
      onPermit={setPermitSearch}
    >
      <main className="workspace-content">
        {view === "overview" && (
          <OverviewDashboard
            data={workspace.data}
            loading={workspace.isLoading}
            error={workspace.isError}
          />
        )}
        {view === "permits" && (
          <PermitExplorer
            key={`${source}:${permitSearch}`}
            source={source}
            initialSearch={permitSearch}
          />
        )}
        {![
          "overview",
          "permits",
          "lab",
          "taxonomy",
          "review",
          "sources",
          "research",
        ].includes(view) && (
          <WorkspaceDetail view={view} data={workspace.data} />
        )}
        <div
          className="legacy-content"
          hidden={
            ![
              "lab",
              "entities",
              "conflicts",
              "sources",
              "taxonomy",
              "review",
              "research",
            ].includes(view)
          }
        >
          <div hidden={!["lab", "entities", "conflicts"].includes(view)}>
            <div className="section-head" id="lab">
              <div>
                <div className="eyebrow">01 / INTERACTIVE WORKSPACE</div>
                <h2>Classification lab</h2>
                <p>
                  Inspect the selected model’s output and supporting evidence.
                </p>
              </div>
              <span className="tag">
                <span /> INFERENCE READY
              </span>
            </div>
            <div className="lab">
              <div className="input-pane">
                <div className="panel-kicker">
                  PERMIT DESCRIPTION <span>TEXT INPUT</span>
                </div>
                <textarea
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  maxLength={12000}
                  placeholder="Paste a permit work description…"
                />
                <div className="input-foot">
                  <span>{description.length} / 12,000 characters</span>
                  <button onClick={() => setDescription("")} className="clear">
                    Clear
                  </button>
                </div>
                <button
                  onClick={classify}
                  disabled={busy || !description.trim()}
                  className="classify"
                >
                  <Sparkles size={16} />
                  {busy ? "Analyzing…" : "Normalize scope"}
                  <ArrowUpRight size={16} />
                </button>
                <p className="privacy">
                  Descriptions are processed locally by this research API.
                </p>
              </div>
              <div className="result-pane">
                <div className="panel-kicker">
                  NORMALIZED OUTPUT{" "}
                  <span>{result ? "LIVE RESULT" : "AWAITING INPUT"}</span>
                </div>
                {error && <div className="error">{error}</div>}
                {result ? (
                  <>
                    <div className="result-main">
                      <div className="result-label">PRIMARY SCOPE</div>
                      <h3>{result.primary_scope.label}</h3>
                      <code>{result.primary_scope.scope_id}</code>
                    </div>
                    <div className="result-grid">
                      <div>
                        <small>LIFECYCLE</small>
                        <b>
                          {result.construction_lifecycle.replaceAll("_", " ")}
                        </b>
                      </div>
                      <div>
                        <small>CONFIDENCE SIGNAL</small>
                        <b>
                          {Math.round(result.confidence_score * 100)}%{" "}
                          <span className="muted">
                            {result.method === "registered_model"
                              ? "model score"
                              : "heuristic"}
                          </span>
                        </b>
                      </div>
                    </div>
                    {result.secondary_scopes.length > 0 && (
                      <div className="chips">
                        {result.secondary_scopes.map((x) => (
                          <span key={x.scope_id}>{x.label}</span>
                        ))}
                      </div>
                    )}
                    <div className="evidence">
                      <small>EVIDENCE TERMS</small>
                      <div>
                        {result.evidence_terms.length ? (
                          result.evidence_terms.map((t) => (
                            <mark key={t}>{t}</mark>
                          ))
                        ) : (
                          <span className="muted">
                            No matching evidence found
                          </span>
                        )}
                      </div>
                    </div>
                    {view === "entities" && (
                      <div className="evidence">
                        <small>EXTRACTED ENTITIES</small>
                        <div>
                          {result.extracted_entities.length ? (
                            result.extracted_entities.map((entity, i) => (
                              <mark key={i}>
                                {entity.type.replaceAll("_", " ")} ·{" "}
                                {entity.text}
                              </mark>
                            ))
                          ) : (
                            <span className="muted">No entities found</span>
                          )}
                        </div>
                      </div>
                    )}
                    <div
                      className={`reviewflag ${result.abstained ? "attention" : ""}`}
                    >
                      <ShieldAlert size={15} />
                      {result.abstained
                        ? "Abstained · human review recommended"
                        : result.method === "registered_model"
                          ? "Model prediction · unreviewed"
                          : "Weak-label heuristic · unreviewed"}
                    </div>
                    {result.lifecycle_scope_conflict && (
                      <div className="reviewflag attention">
                        Lifecycle and scope disagree · review recommended
                      </div>
                    )}
                  </>
                ) : (
                  <div className="empty">
                    <div className="empty-icon">⌁</div>
                    <b>Your normalized scope appears here</b>
                    <span>
                      Submit a description to inspect taxonomy matches and
                      evidence.
                    </span>
                  </div>
                )}
              </div>
            </div>
          </div>
          <div hidden={view !== "sources"}>
            <div className="section-head source-head" id="sources">
              <div>
                <div className="eyebrow">OPERATIONS / SOURCE CATALOG</div>
                <h2>Data sources</h2>
                <p>Official municipal sources configured for ingestion.</p>
              </div>
              <span className="tag">
                {workspace.data?.sources.length ?? "—"} CONFIGURED SOURCES
              </span>
            </div>
            <div className="source-grid">
              {workspace.data?.sources.map((s) => (
                <article className="source-card" key={s.id}>
                  <div>
                    <span className="source-pin" />
                    <small>{s.city.toUpperCase()}</small>
                    <a
                      href={s.url}
                      target="_blank"
                      rel="noreferrer"
                      aria-label={`Open ${s.city} source`}
                    >
                      ↗
                    </a>
                  </div>
                  <h3>{s.city} permits</h3>
                  <code>{s.id}</code>
                  <p>Official source configuration</p>
                </article>
              ))}
            </div>
          </div>
          <div hidden={view !== "taxonomy"}>
            <div className="section-head taxonomy-head" id="taxonomy">
              <div>
                <div className="eyebrow">
                  03 / VERSIONED ANALYTICAL VOCABULARY
                </div>
                <h2>Taxonomy, with evidence.</h2>
                <p>
                  Phrase matches support review. They do not substitute for
                  reviewed labels.
                </p>
              </div>
              <span className="tag">
                v{overview?.taxonomy_version || "1.1.0"}
              </span>
            </div>
            <div className="taxonomy-strip">
              <span>RENOVATION & ALTERATION</span>
              <span>STRUCTURAL WORK</span>
              <span>BUILDING ENVELOPE</span>
              <span>BUILDING SYSTEMS</span>
              <span>SITE & EXTERIOR</span>
              <span>ENERGY IMPROVEMENTS</span>
              <span>DEMOLITION</span>
              <span>ADMINISTRATIVE</span>
            </div>
            <label className="detail-search taxonomy-search">
              Search taxonomy
              <input
                value={taxonomySearch}
                onChange={(e) => setTaxonomySearch(e.target.value)}
                placeholder="Scope name or identifier"
              />
            </label>
            <div className="taxonomy-grid">
              {taxonomy?.scopes
                .filter(
                  (scope) =>
                    scope.status !== "deprecated" &&
                    `${scope.id} ${scope.label}`
                      .toLowerCase()
                      .includes(taxonomySearch.toLowerCase()),
                )
                .map((scope) => (
                  <article className="taxonomy-item" key={scope.id}>
                    <code>{scope.id}</code>
                    <h3>{scope.label}</h3>
                    <small>{scope.lifecycle.replaceAll("_", " ")}</small>
                  </article>
                ))}
            </div>
          </div>
          <div hidden={view !== "review"}>
            <div className="section-head review-head" id="review">
              <div>
                <div className="eyebrow">04 / HUMAN-IN-THE-LOOP</div>
                <h2>Review studio</h2>
                <p>
                  Record every correction as a versioned annotation. No
                  correction retrains a model automatically.
                </p>
              </div>
              <a
                className="review-export"
                href="/api/v1/reviews/export"
                target="_blank"
                rel="noreferrer"
              >
                Export approved annotations ↗
              </a>
            </div>
            <div className="review-studio">
              <div className="review-queue">
                <div className="panel-kicker">
                  PERMIT QUEUE <span>{permits.length} LOADED</span>
                </div>
                <input
                  className="review-search"
                  aria-label="Search ingested permits"
                  placeholder="Filter descriptions…"
                  onKeyDown={(e) => {
                    if (e.key === "Enter") loadPermits(e.currentTarget.value);
                  }}
                />
                <div className="queue-list">
                  {permits.map((p) => (
                    <button
                      key={p.record_id}
                      className={`queue-item ${selectedId === p.record_id ? "selected" : ""}`}
                      onClick={() => {
                        selectPermit(p.record_id);
                      }}
                    >
                      <small>
                        {p.municipality_id.replaceAll("-", " ").toUpperCase()}
                      </small>
                      <span>
                        {p.processed_description || "No description provided"}
                      </span>
                      <code>{p.issued_date || p.record_id.slice(0, 10)}</code>
                    </button>
                  ))}
                  {permits.length === 0 && (
                    <div className="queue-empty">
                      <b>No ingested records</b>
                      <span>
                        Ingest a source to start a real permit review.
                      </span>
                      <code>
                        uv run scopeatlas ingest &lt;source-id&gt; --limit 100
                      </code>
                    </div>
                  )}
                </div>
              </div>
              <div className="review-detail">
                {permits.find((p) => p.record_id === selectedId) ? (
                  <>
                    <div className="panel-kicker">
                      SELECTED RECORD{" "}
                      <span>BLIND REVIEW · PREDICTIONS HIDDEN</span>
                    </div>
                    <div className="review-description">
                      {permits.find((p) => p.record_id === selectedId)
                        ?.processed_description || "No description provided"}
                    </div>
                    <div className="review-meta">
                      {
                        permits.find((p) => p.record_id === selectedId)
                          ?.municipality_id
                      }{" "}
                      <span>·</span>{" "}
                      {
                        permits.find((p) => p.record_id === selectedId)
                          ?.source_permit_type
                      }
                    </div>
                    <label className="review-field">
                      REVIEWER IDENTIFIER
                      <input
                        value={reviewer}
                        onChange={(e) => setReviewer(e.target.value)}
                        maxLength={120}
                        placeholder="Name or reviewer ID"
                      />
                    </label>
                    <label className="review-field">
                      PRIMARY SCOPE
                      <select
                        value={scopeId}
                        onChange={(e) => setScopeId(e.target.value)}
                        disabled={insufficient}
                      >
                        <option value="">Choose a taxonomy scope…</option>
                        {taxonomy?.scopes
                          .filter((s) => s.status !== "deprecated")
                          .map((s) => (
                            <option key={s.id} value={s.id}>
                              {s.label} · {s.id}
                            </option>
                          ))}
                      </select>
                    </label>
                    <label className="review-field">
                      SECONDARY SCOPES{" "}
                      <select
                        multiple
                        size={4}
                        value={secondaryScopes}
                        onChange={(e) =>
                          setSecondaryScopes(
                            Array.from(
                              e.currentTarget.selectedOptions,
                              (o) => o.value,
                            ),
                          )
                        }
                      >
                        {taxonomy?.scopes
                          .filter(
                            (s) =>
                              s.id !== scopeId && s.status !== "deprecated",
                          )
                          .map((s) => (
                            <option key={s.id} value={s.id}>
                              {s.label} · {s.id}
                            </option>
                          ))}
                      </select>
                      <small>
                        Use Command or Control to select several scopes.
                      </small>
                    </label>
                    <label className="review-field">
                      TRADES{" "}
                      <select
                        multiple
                        size={4}
                        value={selectedTrades}
                        onChange={(e) =>
                          setSelectedTrades(
                            Array.from(
                              e.currentTarget.selectedOptions,
                              (o) => o.value,
                            ),
                          )
                        }
                      >
                        {taxonomy?.trades.map((t) => (
                          <option key={t} value={t}>
                            {t.replaceAll("_", " ")}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="review-field">
                      LIFECYCLE
                      <select
                        value={lifecycle}
                        onChange={(e) => setLifecycle(e.target.value)}
                      >
                        <option value="">Not annotated</option>
                        {taxonomy?.lifecycle.map((value) => (
                          <option key={value} value={value}>
                            {value.replaceAll("_", " ")}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="review-field">
                      BUILDING USE
                      <select
                        value={buildingUse}
                        onChange={(e) => setBuildingUse(e.target.value)}
                      >
                        <option value="">Not annotated</option>
                        {taxonomy?.building_use.map((value) => (
                          <option key={value} value={value}>
                            {value.replaceAll("_", " ")}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="insufficient">
                      <input
                        type="checkbox"
                        checked={insufficient}
                        onChange={(e) => setInsufficient(e.target.checked)}
                      />{" "}
                      Insufficient information to classify
                    </label>
                    <label className="review-field">
                      REVIEWER NOTES
                      <textarea
                        value={reviewNotes}
                        onChange={(e) => setReviewNotes(e.target.value)}
                        maxLength={4000}
                        placeholder="Describe evidence, ambiguity, or terminology concerns…"
                      />
                    </label>
                    <div className="review-actions">
                      <button
                        disabled={
                          !reviewer.trim() ||
                          (!scopeId && !insufficient) ||
                          reviewBusy
                        }
                        onClick={() => saveReview("draft")}
                      >
                        Save draft
                      </button>
                      <button
                        disabled={
                          !reviewer.trim() ||
                          (!scopeId && !insufficient) ||
                          reviewBusy
                        }
                        onClick={() => saveReview("approved")}
                      >
                        Approve annotation
                      </button>
                    </div>
                    {reviewMessage && (
                      <div className="review-message">{reviewMessage}</div>
                    )}
                    <p className="review-caveat">
                      Approving creates an immutable annotation record. Approved
                      labels can be exported for supervised training.
                    </p>
                    {reviewHistory.length > 0 && (
                      <div className="review-history">
                        <small>RECENT ANNOTATION HISTORY</small>
                        {reviewHistory.slice(0, 5).map((h) => (
                          <div key={h.annotation_id}>
                            <span>
                              {h.annotation_status.toUpperCase()} ·{" "}
                              {h.reviewer_id}
                            </span>
                            <b>
                              {h.primary_scope || "Insufficient information"}
                            </b>
                            <time>
                              {new Date(h.created_at).toLocaleDateString()}
                            </time>
                          </div>
                        ))}
                      </div>
                    )}
                  </>
                ) : (
                  <div className="empty review-no-selection">
                    <b>Select an ingested permit</b>
                    <span>
                      Its prediction remains hidden during annotation.
                    </span>
                  </div>
                )}
              </div>
            </div>
          </div>
          <div hidden={view !== "research"}>
            <div className="lower" id="research">
              <div className="lower-card">
                <div className="lower-icon teal">
                  <Workflow />
                </div>
                <div>
                  <div className="eyebrow">RESEARCH DESIGN</div>
                  <h3>Test the city you’ve never seen.</h3>
                  <p>
                    Random record splits can mask municipal terminology leakage.
                    ScopeAtlas prepares city-held-out evaluation folds so
                    generalization is measured against truly unseen
                    jurisdictions.
                  </p>
                  <span className="protocol-label">METHOD · CITY-HELD-OUT</span>
                </div>
                <div className="fold-art">
                  <span>TRAIN</span>
                  <i />
                  <i />
                  <i />
                  <i />
                  <b>HOLDOUT</b>
                  <strong />
                </div>
              </div>
              <div className="lower-card taxonomy-card">
                <div className="lower-icon blue">
                  <Layers3 />
                </div>
                <div>
                  <div className="eyebrow">VERSIONED CLASSIFICATION</div>
                  <h3>A taxonomy built for analysis.</h3>
                  <p>
                    Lifecycle, work scope, trades and building use stay
                    distinct. The taxonomy is analytical, extensible and
                    explicitly not a building code.
                  </p>
                  <div className="tax-count">
                    <b>
                      {taxonomy?.scopes.filter((s) => s.status !== "deprecated")
                        .length ?? "—"}
                    </b>{" "}
                    scope classes <span>·</span>{" "}
                    <b>{taxonomy?.lifecycle.length ?? "—"}</b> lifecycle labels
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </main>
    </WorkspaceShell>
  );
}
