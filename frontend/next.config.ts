import type { NextConfig } from "next";

const dev = process.env.NODE_ENV === "development";

// The site is plain files that the public service hands out. While developing, `next dev` passes API calls to that service.
const config: NextConfig = dev
  ? { rewrites: async () => [{ source: "/api/v1/:path*", destination: "http://127.0.0.1:8000/api/v1/:path*" }] }
  : { output: "export", trailingSlash: true }; // each page its own folder, which the public service hands out as is

export default config;
