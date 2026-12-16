"use client";
import {
  Activity,
  ArrowUpRight,
  Layers3,
  MapPinned,
  Moon,
  ShieldAlert,
  Sparkles,
  Sun,
  Workflow,
} from "lucide-react";
import { useEffect, useState } from "react";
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
};
const nav = [
  ["Overview", "◉"],
  ["Classification lab", "⌁"],
  ["Source inventory", "▤"],
  ["Taxonomy", "⌘"],
  ["Research protocol", "⌗"],
  ["Review studio", "◇"],
];
export default function Home() {
  const [active, setActive] = useState("#overview"),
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
        `${API}/api/v1/permits?limit=50&query=${encodeURIComponent(query)}`,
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
    fetch(`${API}/api/v1/permits?limit=50`)
      .then((r) => r.json())
      .then((data) => {
        setPermits(data.items);
        if (data.items.length) setSelectedId(data.items[0].record_id);
      })
      .catch((e) =>
        setReviewMessage(
          e instanceof Error ? e.message : "Could not load permits",
        ),
      );
  }, []);
  useEffect(() => {
    if (selectedId)
      fetch(`${API}/api/v1/permits/${encodeURIComponent(selectedId)}/reviews`)
        .then((r) => r.json())
        .then((data) => setReviewHistory(data.items))
        .catch(() => setReviewHistory([]));
  }, [selectedId]);
  useEffect(() => {
    const update = () => setActive(window.location.hash || "#overview");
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
        body: JSON.stringify({ description }),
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
  const count = (overview?.record_count ?? 0).toLocaleString();
  return (
    <main className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brandmark">S</span>
          <span>
            <b>ScopeAtlas</b>
            <small>CONSTRUCTION INTELLIGENCE</small>
          </span>
        </div>
        <div className="workspace">RESEARCH WORKSPACE</div>
        <nav>
          {nav.map(([label, icon], i) => (
            <a
              className={
                active ===
                [
                  "#overview",
                  "#lab",
                  "#sources",
                  "#taxonomy",
                  "#research",
                  "#review",
                ][i]
                  ? "active"
                  : ""
              }
              href={
                [
                  "#overview",
                  "#lab",
                  "#sources",
                  "#taxonomy",
                  "#research",
                  "#review",
                ][i]
              }
              key={label}
            >
              <span className="navicon">{icon}</span>
              {label}
              {i === 1 && <span className="live-dot" />}
            </a>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="statusline">
            <i /> Local research environment
          </div>
          <div className="user">
            <div className="avatar">SA</div>
            <span>
              <b>ScopeAtlas</b>
              <small>Research workspace</small>
            </span>
          </div>
        </div>
      </aside>
      <section className="main">
        <header className="topbar">
          <div className="crumb">
            Research <span>/</span>{" "}
            <b>
              {nav[
                [
                  "#overview",
                  "#lab",
                  "#sources",
                  "#taxonomy",
                  "#research",
                  "#review",
                ].indexOf(active)
              ]?.[0] || "Overview"}
            </b>
          </div>
          <div className="top-actions">
            <div className="live-label">
              <i /> LOCAL
            </div>
            <button
              type="button"
              className="iconbtn theme-toggle"
              onClick={() => {
                const meta = document.querySelector(
                  'meta[name="color-scheme"]',
                ) as HTMLMetaElement | null;
                if (!meta) return;
                const systemDark = window.matchMedia(
                  "(prefers-color-scheme: dark)",
                ).matches;
                const currentDark =
                  meta.content === "dark" ||
                  (meta.content === "light dark" && systemDark);
                const next = currentDark ? "light" : "dark";
                const matchesSystem =
                  (next === "dark" && systemDark) ||
                  (next === "light" && !systemDark);
                try {
                  if (matchesSystem) localStorage.removeItem("color-scheme");
                  else localStorage.setItem("color-scheme", next);
                } catch {}
                meta.content = matchesSystem ? "light dark" : next;
              }}
              aria-label="Toggle color theme"
            >
              <Moon size={14} className="theme-icon-dark" aria-hidden="true" />
              <Sun size={14} className="theme-icon-light" aria-hidden="true" />
            </button>
          </div>
        </header>
        <div className="content" id="overview">
          <div className="eyebrow">
            <span /> CROSS-MUNICIPALITY RESEARCH PLATFORM{" "}
            <span className="date">
              BUILD 0.1 · TAXONOMY {overview?.taxonomy_version || "1.1.0"}
            </span>
          </div>
          <div className="hero">
            <div>
              <h1>
                One construction language.
                <br />
                <em>Many municipal dialects.</em>
              </h1>
              <p>
                Normalize permit scopes across city boundaries. Inspect every
                label, trace the evidence, and measure what models can truly
                generalize.
              </p>
              <div className="hero-links">
                <a href="#lab">
                  Open classification lab <ArrowUpRight size={15} />
                </a>
                <a href="#research">
                  Research methodology <ArrowUpRight size={15} />
                </a>
              </div>
            </div>
            <div className="hero-art" aria-label="Abstract layered city map">
              <div className="ring ring1" />
              <div className="ring ring2" />
              <div className="ring ring3" />
              <div className="crosshair">
                SCOPE
                <br />
                <b>↗</b>
              </div>
              <span className="pin p1" />
              <span className="pin p2" />
              <span className="pin p3" />
              <span className="maptag">CITY A</span>
              <span className="maptag m2">CITY B</span>
            </div>
          </div>
          <div className="metrics">
            <Metric
              icon={<Layers3 />}
              label="PERMIT RECORDS"
              value={count}
              note={overview?.data_status || "Loading source inventory"}
              accent="teal"
            />
            <Metric
              icon={<MapPinned />}
              label="MUNICIPALITIES"
              value={String(overview?.municipality_count ?? 0).padStart(2, "0")}
              note="Official source adapters"
              accent="blue"
            />
            <Metric
              icon={<Activity />}
              label="DESCRIPTION COVERAGE"
              value={
                overview?.description_coverage === null ||
                overview?.description_coverage === undefined
                  ? "—"
                  : `${Math.round(overview.description_coverage * 100)}%`
              }
              note="Observed data only"
              accent="amber"
            />
            <Metric
              icon={<ShieldAlert />}
              label="REVIEWED MODEL"
              value="—"
              note="Awaiting reviewed labels"
              accent="coral"
            />
          </div>
          <div className="section-head" id="lab">
            <div>
              <div className="eyebrow">01 / INTERACTIVE WORKSPACE</div>
              <h2>Classification lab</h2>
              <p>
                Explore the transparent weak-label baseline. Every output is
                marked for review.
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
                        <span className="muted">heuristic</span>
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
                  <div
                    className={`reviewflag ${result.abstained ? "attention" : ""}`}
                  >
                    <ShieldAlert size={15} />
                    {result.abstained
                      ? "Abstained · human review recommended"
                      : "Weak-label heuristic · unreviewed"}
                  </div>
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
          <div className="section-head source-head" id="sources">
            <div>
              <div className="eyebrow">02 / VERIFIED PORTAL SCHEMAS</div>
              <h2>Source inventory</h2>
              <p>
                Official source records are distinct observations with
                city-specific meaning.
              </p>
            </div>
            <span className="tag">6 SCHEMAS VERIFIED · 0 RECORDS BUNDLED</span>
          </div>
          <div className="source-grid">
            <Source
              city="CHICAGO, IL"
              dataset="Building Permits"
              id="ydr8-5enu"
              field="work_description"
              href="https://data.cityofchicago.org/Buildings/Building-Permits/ydr8-5enu"
              note="Permit-level records · phase and trade granularity varies"
            />
            <Source
              city="SEATTLE, WA"
              dataset="Building Permits"
              id="76t5-zqzr"
              field="description"
              href="https://data.seattle.gov/Permitting/Building-Permits/76t5-zqzr"
              note="Mapped permit classes · project linkage needs review"
            />
            <Source
              city="AUSTIN, TX"
              dataset="Issued Construction Permits"
              id="3syk-w9eu"
              field="description"
              href="https://data.austintexas.gov/Building-and-Development/Issued-Construction-Permits/3syk-w9eu"
              note="Building and trade authorizations · distinct permit types"
            />
            <Source
              city="LOS ANGELES, CA"
              dataset="Building and Safety Permits"
              id="gwh9-jnip"
              field="work_desc"
              href="https://data.lacity.org/City-Infrastructure-Service-Requests/Building-and-Safety-Building-Permits-Submitted-fro/gwh9-jnip"
              note="Submissions from 2020 · descriptions and work types"
            />
            <Source
              city="SAN FRANCISCO, CA"
              dataset="Building Permits"
              id="i98e-djp9"
              field="description"
              href="https://data.sf.gov/Housing-and-Buildings/Building-Permits/i98e-djp9"
              note="Building inspection applications · status history"
            />
            <Source
              city="NEW ORLEANS, LA"
              dataset="Permits"
              id="rcm3-fn58"
              field="description"
              href="https://data.nola.gov/Housing-Land-Use-and-Blight/Permits/rcm3-fn58"
              note="Nightly permit feed · filter permit divisions"
            />
          </div>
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
          <div className="section-head review-head" id="review">
            <div>
              <div className="eyebrow">04 / HUMAN-IN-THE-LOOP</div>
              <h2>Review studio</h2>
              <p>
                Record every correction as a versioned annotation. No correction
                retrains a model automatically.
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
                    <span>Ingest a source to start a real permit review.</span>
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
                      {taxonomy?.scopes.filter((s) => s.status !== "deprecated").map((s) => (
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
                        .filter((s) => s.id !== scopeId && s.status !== "deprecated")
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
                    <select value={lifecycle} onChange={(e) => setLifecycle(e.target.value)}>
                      <option value="">Not annotated</option>
                      {taxonomy?.lifecycle.map((value) => (
                        <option key={value} value={value}>{value.replaceAll("_", " ")}</option>
                      ))}
                    </select>
                  </label>
                  <label className="review-field">
                    BUILDING USE
                    <select value={buildingUse} onChange={(e) => setBuildingUse(e.target.value)}>
                      <option value="">Not annotated</option>
                      {taxonomy?.building_use.map((value) => (
                        <option key={value} value={value}>{value.replaceAll("_", " ")}</option>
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
                          <b>{h.primary_scope || "Insufficient information"}</b>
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
                  <span>Its prediction remains hidden during annotation.</span>
                </div>
              )}
            </div>
          </div>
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
                  generalization is measured against truly unseen jurisdictions.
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
                  Lifecycle, work scope, trades and building use stay distinct.
                  The taxonomy is analytical, extensible and explicitly not a
                  building code.
                </p>
                <div className="tax-count">
                  <b>{taxonomy?.scopes.filter((s) => s.status !== "deprecated").length ?? "—"}</b>{" "}
                  scope classes <span>·</span> <b>{taxonomy?.lifecycle.length ?? "—"}</b>{" "}
                  lifecycle labels
                </div>
              </div>
            </div>
          </div>
          <footer>
            <span>
              ScopeAtlas <i>·</i> Construction terminology intelligence
            </span>
            <span>
              Research outputs require human validation <i>·</i> No findings
              reported
            </span>
          </footer>
        </div>
      </section>
    </main>
  );
}
function Source({
  city,
  dataset,
  id,
  field,
  href,
  note,
}: {
  city: string;
  dataset: string;
  id: string;
  field: string;
  href: string;
  note: string;
}) {
  return (
    <article className="source-card">
      <div>
        <span className="source-pin" />
        <small>{city}</small>
        <a
          href={href}
          target="_blank"
          rel="noreferrer"
          aria-label={`Open ${city} official data portal`}
        >
          ↗
        </a>
      </div>
      <h3>{dataset}</h3>
      <code>{id}</code>
      <p>{note}</p>
      <footer>
        DESCRIPTION FIELD <b>{field}</b>
      </footer>
    </article>
  );
}
function Metric({
  icon,
  label,
  value,
  note,
  accent,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  note: string;
  accent: string;
}) {
  return (
    <div className="metric">
      <div className={`metric-icon ${accent}`}>{icon}</div>
      <div className="metric-label">{label}</div>
      <strong>{value}</strong>
      <small>{note}</small>
    </div>
  );
}
