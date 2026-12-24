import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Next writes AGENTS.md into the project on boot; we keep docs in the repo
  // root instead of generating one per service.
  agentRules: false,
  experimental: {
    agentUpgrade: false,
  },
};

export default nextConfig;
