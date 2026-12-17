export type WorkspaceData = {
  total: number;
  described: number;
  analyzed: number;
  limit: number;
  classified: number;
  unfamiliar: number;
  taxonomy_count: number;
  taxonomy_version: string;
  municipalities: {
    id: string;
    count: number;
    coordinates: [number, number] | null;
  }[];
  scopes: { id: string; label: string; count: number }[];
  links: { city: string; scope: string; count: number }[];
  confidence: { bucket: string; count: number }[];
  sources: { id: string; city: string; url: string }[];
  models: { id: string; label: string }[];
  active_model: {
    id: string;
    version: string;
    evaluations: {
      split_type: string;
      metric: string;
      value: number;
      n: number;
      held_out_municipality?: string;
    }[];
  } | null;
  review_activity: { date: string; count: number }[];
};
export async function api<T>(path: string): Promise<T> {
  const response = await fetch(
    `${process.env.NEXT_PUBLIC_API_URL || ""}${path}`,
  );
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return response.json() as Promise<T>;
}
export function cityName(id: string) {
  return id
    .replace(/-[a-z]{2}$/, "")
    .split("-")
    .map((s) => s.charAt(0).toUpperCase() + s.slice(1))
    .join(" ");
}
