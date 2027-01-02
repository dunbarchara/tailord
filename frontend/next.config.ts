import path from "node:path";
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Only the Azure Container Apps fallback image (frontend/Dockerfile) needs this; Workers builds ignore it.
  output: 'standalone',
  // The repo root has its own package-lock.json (dev orchestration); pin Turbopack to this app.
  turbopack: {
    root: path.resolve(__dirname),
    // Import .html content (the legal pages) as a string, so it ships inside the server code.
    // Workers has no project files to read at run time.
    rules: { '*.html': { type: 'text' } },
  },
  images: {
    remotePatterns: [
      {
        protocol: 'https',
        hostname: 'lh3.googleusercontent.com',
      },
    ],
  },
};

export default nextConfig;
