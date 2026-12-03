import { defineConfig } from "vite";

const apiProxyTarget = process.env.API_PROXY_TARGET || "http://127.0.0.1:3001";

export default defineConfig({
  server: {
    host: "0.0.0.0",
    port: 3000,
    allowedHosts: true,
    proxy: {
      "/api": { target: apiProxyTarget, changeOrigin: true },
      "/health": { target: apiProxyTarget, changeOrigin: true },
      "/_blob": { target: apiProxyTarget, changeOrigin: true },
    },
  },
});
