import nextVitals from "eslint-config-next/core-web-vitals";

const config = [
  ...nextVitals,
  { ignores: ["node_modules/**", ".next/**", "next-env.d.ts"] },
];
export default config;
