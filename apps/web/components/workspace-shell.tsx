"use client";
import * as Collapsible from "@radix-ui/react-collapsible";
import { Command } from "cmdk";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  BookOpen,
  Boxes,
  Building2,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  ClipboardList,
  Command as CommandIcon,
  Database,
  FileText,
  FlaskConical,
  Gauge,
  GitCompare,
  Layers3,
  ListFilter,
  Map,
  Menu,
  Moon,
  Network,
  PanelLeftClose,
  Search,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Sun,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Dialog } from "@/components/ui/dialog";
import { Select } from "@/components/ui/select";
import { api, cityName, type WorkspaceData } from "@/lib/workspace";

export const groups: {
  name: string;
  items: { id: string; label: string; icon: LucideIcon }[];
}[] = [
  {
    name: "Observatory",
    items: [
      { id: "overview", label: "Overview", icon: Building2 },
      { id: "permits", label: "Permit explorer", icon: ClipboardList },
      { id: "atlas", label: "Municipality atlas", icon: Map },
    ],
  },
  {
    name: "Intelligence",
    items: [
      { id: "lab", label: "Classification lab", icon: Sparkles },
      { id: "taxonomy", label: "Construction taxonomy", icon: Layers3 },
      { id: "entities", label: "Entity inspector", icon: Boxes },
      { id: "semantic", label: "Semantic atlas", icon: Network },
      { id: "terminology", label: "Terminology intelligence", icon: BookOpen },
      { id: "conflicts", label: "Classification conflicts", icon: GitCompare },
    ],
  },
  {
    name: "Research",
    items: [
      { id: "benchmark", label: "Generalization benchmark", icon: Gauge },
      { id: "experiments", label: "Experiment explorer", icon: FlaskConical },
      { id: "models", label: "Model comparison", icon: SlidersHorizontal },
      { id: "confidence", label: "Confidence analysis", icon: Activity },
      { id: "errors", label: "Error analysis", icon: ListFilter },
    ],
  },
  {
    name: "Operations",
    items: [
      { id: "review", label: "Review studio", icon: ShieldCheck },
      {
        id: "annotations",
        label: "Annotation management",
        icon: ClipboardList,
      },
      { id: "registry", label: "Model registry", icon: Database },
      { id: "sources", label: "Data sources", icon: Layers3 },
      { id: "runs", label: "Pipeline runs", icon: Workflow },
    ],
  },
  {
    name: "Resources",
    items: [
      { id: "research", label: "Methodology", icon: CircleHelp },
      { id: "documentation", label: "Documentation", icon: FileText },
      { id: "settings", label: "Settings", icon: Settings },
    ],
  },
];
export const destinations = groups.flatMap((g) =>
  g.items.map((item) => ({ ...item, group: g.name })),
);
export function validView(hash: string) {
  const id = hash.replace(/^#/, "");
  return destinations.some((d) => d.id === id) ? id : "overview";
}

type PermitHit = {
  record_id: string;
  municipality_id: string;
  processed_description: string;
};
export function WorkspaceShell({
  view,
  source,
  setSource,
  model,
  setModel,
  data,
  taxonomyScopes,
  children,
  onPermit,
  onScope,
}: {
  view: string;
  source: string;
  setSource: (s: string) => void;
  model: string;
  setModel: (s: string) => void;
  data?: WorkspaceData;
  taxonomyScopes: { id: string; label: string }[];
  children: ReactNode;
  onPermit: (text: string) => void;
  onScope: (text: string) => void;
}) {
  const [collapsed, setCollapsed] = useState(false);
  const [palette, setPalette] = useState(false);
  const [search, setSearch] = useState("");
  const hits = useQuery({
    queryKey: ["global-search", search, source],
    queryFn: () =>
      api<{ items: PermitHit[] }>(
        `/api/v1/permits?limit=8&query=${encodeURIComponent(search)}${source === "all" ? "" : `&source_id=${encodeURIComponent(source)}`}`,
      ),
    enabled: palette && search.trim().length >= 2,
  });
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => {
      if (window.innerWidth < 900) setCollapsed(true);
    });
    const handler = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPalette((p) => !p);
      }
    };
    window.addEventListener("keydown", handler);
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener("keydown", handler);
    };
  }, []);
  function toggleTheme() {
    const meta = document.querySelector<HTMLMetaElement>(
      'meta[name="color-scheme"]',
    );
    if (!meta) return;
    const dark =
      meta.content === "dark" ||
      (meta.content === "light dark" &&
        window.matchMedia("(prefers-color-scheme: dark)").matches);
    const next = dark ? "light" : "dark";
    meta.content = next;
    try {
      localStorage.setItem("color-scheme", next);
    } catch {}
  }
  function navigate(id: string) {
    window.history.pushState(null, "", `#${id}`);
    window.dispatchEvent(new HashChangeEvent("hashchange"));
    setPalette(false);
    setSearch("");
    if (window.innerWidth < 900) setCollapsed(true);
  }
  const current = destinations.find((d) => d.id === view) || destinations[0];
  return (
    <div className={`workspace-app ${collapsed ? "sidebar-collapsed" : ""}`}>
      <aside className="workspace-sidebar" aria-label="Workspace navigation">
        <div className="sidebar-brand-row">
          <a
            className="workspace-brand"
            href="#overview"
            aria-label="ScopeAtlas overview"
          >
            <span className="brand-symbol">
              <Building2 size={23} strokeWidth={1.6} />
            </span>
            <span>
              <b>ScopeAtlas</b>
              <small>CONSTRUCTION OBSERVATORY</small>
            </span>
          </a>
          <button
            className="mobile-close"
            onClick={() => setCollapsed(true)}
            aria-label="Close navigation"
          >
            <PanelLeftClose size={17} />
          </button>
        </div>
        <nav aria-label="Workspace sections">
          {groups.map((group) => (
            <Collapsible.Root
              key={group.name}
              defaultOpen
              className="nav-group"
            >
              <Collapsible.Trigger className="nav-group-title">
                <span>{group.name}</span>
                <ChevronDown size={13} />
              </Collapsible.Trigger>
              <Collapsible.Content>
                {group.items.map((item) => (
                  <a
                    key={item.id}
                    href={`#${item.id}`}
                    onClick={() => {
                      if (window.innerWidth < 900) setCollapsed(true);
                    }}
                    className={`workspace-nav-link ${view === item.id ? "selected" : ""}`}
                    aria-current={view === item.id ? "page" : undefined}
                    title={item.label}
                  >
                    <item.icon size={17} strokeWidth={1.7} />
                    <span>{item.label}</span>
                    {view === item.id && <i />}
                  </a>
                ))}
              </Collapsible.Content>
            </Collapsible.Root>
          ))}
        </nav>
        <div className="sidebar-foot">
          <span className="status-indicator" /> <span>Local workspace</span>
        </div>
      </aside>
      <div className="workspace-main">
        <header className="workspace-header">
          <button
            className="header-icon"
            onClick={() => setCollapsed((c) => !c)}
            aria-label="Toggle navigation"
          >
            {collapsed ? <Menu size={19} /> : <PanelLeftClose size={19} />}
          </button>
          <div className="workspace-crumb">
            <span>{current.group}</span>
            <ChevronRight size={14} />
            <b>{current.label}</b>
          </div>
          <div className="header-tools">
            <button
              className="search-trigger"
              aria-label="Search workspace"
              onClick={() => setPalette(true)}
            >
              <Search size={16} />
              <span>Search workspace</span>
              <kbd>
                <CommandIcon size={11} /> K
              </kbd>
            </button>
            <Select
              label="Dataset selector"
              value={source}
              onChange={setSource}
              options={[
                { id: "all", label: "All datasets" },
                ...(data?.sources || []).map((s) => ({
                  id: s.id,
                  label: s.city,
                })),
              ]}
            />
            <Select
              label="Model selector"
              value={model}
              onChange={setModel}
              options={
                data?.models || [{ id: "rules", label: "Rule baseline" }]
              }
            />
            <button
              className="header-icon"
              onClick={toggleTheme}
              aria-label="Toggle color theme"
            >
              <Moon size={18} className="theme-icon-dark" />
              <Sun size={18} className="theme-icon-light" />
            </button>
          </div>
        </header>
        {children}
      </div>
      <Dialog open={palette} onOpenChange={setPalette} title="Search workspace">
        <Command className="command-palette" shouldFilter={false}>
          <div className="command-input">
            <Search size={19} />
            <Command.Input
              autoFocus
              placeholder="Search sections or permit descriptions…"
              value={search}
              onValueChange={setSearch}
            />
          </div>
          <Command.List>
            <Command.Empty>No matching results.</Command.Empty>
            <Command.Group heading="Workspace sections">
              {destinations
                .filter((d) =>
                  `${d.label} ${d.group}`
                    .toLowerCase()
                    .includes(search.toLowerCase()),
                )
                .map((d) => (
                  <Command.Item
                    key={d.id}
                    value={d.id}
                    onSelect={() => navigate(d.id)}
                  >
                    <d.icon size={16} />
                    {d.label}
                    <small>{d.group}</small>
                  </Command.Item>
                ))}
            </Command.Group>
            {search.trim().length >= 2 && (
              <>
                <Command.Group heading="Datasets">
                  {data?.sources
                    .filter((s) =>
                      `${s.city} ${s.id}`
                        .toLowerCase()
                        .includes(search.toLowerCase()),
                    )
                    .map((s) => (
                      <Command.Item
                        key={s.id}
                        value={`dataset:${s.id}`}
                        onSelect={() => {
                          setSource(s.id);
                          navigate("overview");
                        }}
                      >
                        <Layers3 size={16} />
                        {s.city}
                        <small>Dataset</small>
                      </Command.Item>
                    ))}
                </Command.Group>
                <Command.Group heading="Models">
                  {data?.models
                    .filter((m) =>
                      m.label.toLowerCase().includes(search.toLowerCase()),
                    )
                    .map((m) => (
                      <Command.Item
                        key={m.id}
                        value={`model:${m.id}`}
                        onSelect={() => {
                          setModel(m.id);
                          navigate("lab");
                        }}
                      >
                        <Sparkles size={16} />
                        {m.label}
                        <small>Model</small>
                      </Command.Item>
                    ))}
                </Command.Group>
                <Command.Group heading="Taxonomy">
                  {taxonomyScopes
                    .filter((s) =>
                      `${s.label} ${s.id}`
                        .toLowerCase()
                        .includes(search.toLowerCase()),
                    )
                    .slice(0, 8)
                    .map((s) => (
                      <Command.Item
                        key={s.id}
                        value={`scope:${s.id}`}
                        onSelect={() => {
                          onScope(s.id);
                          navigate("taxonomy");
                        }}
                      >
                        <Boxes size={16} />
                        {s.label}
                        <small>{s.id}</small>
                      </Command.Item>
                    ))}
                </Command.Group>
              </>
            )}
            {search.trim().length >= 2 && (
              <Command.Group heading="Permits">
                {hits.data?.items.map((p) => (
                  <Command.Item
                    key={p.record_id}
                    value={p.record_id}
                    onSelect={() => {
                      onPermit(p.processed_description);
                      navigate("permits");
                    }}
                  >
                    <ClipboardList size={16} />
                    <span>{p.processed_description}</span>
                    <small>{cityName(p.municipality_id)}</small>
                  </Command.Item>
                ))}
                {hits.isFetching && (
                  <p className="command-note">Searching permits…</p>
                )}
                {hits.isError && (
                  <p className="command-note">Permit search is unavailable.</p>
                )}
              </Command.Group>
            )}
          </Command.List>
        </Command>
      </Dialog>
    </div>
  );
}
