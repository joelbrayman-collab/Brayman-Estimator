import type { NextConfig } from "next";

// HostPapa serves the marketing site from static directory indexes.
const nextConfig: NextConfig = {
  output: "export",
  typescript: { tsconfigPath: "tsconfig.static.json" },
  trailingSlash: true,
  images: { unoptimized: true },
};

export default nextConfig;
