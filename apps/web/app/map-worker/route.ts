import { readFile } from "node:fs/promises";
import path from "node:path";
export const runtime = "nodejs";
export async function GET() {
  const worker = await readFile(
    path.join(
      process.cwd(),
      "node_modules/maplibre-gl/dist/maplibre-gl-worker.mjs",
    ),
    "utf8",
  );
  return new Response(worker, {
    headers: {
      "Content-Type": "text/javascript; charset=utf-8",
      "Cache-Control": "public, max-age=3600",
    },
  });
}
