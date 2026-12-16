import type { NextConfig } from "next";
import path from "node:path";
import { fileURLToPath } from "node:url";

const apiOrigin = process.env.SCOPEATLAS_API_ORIGIN || "http://127.0.0.1:8000";
const configDirectory = path.dirname(fileURLToPath(import.meta.url));
const config: NextConfig = {
  poweredByHeader: false,
  turbopack: { root: configDirectory },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiOrigin}/api/:path*` }];
  },
};
export default config;
