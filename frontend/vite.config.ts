import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 把 React 控制台构建到 FastAPI 静态目录。
export default defineConfig({
  plugins: [react()],
  base: "/",
  build: {
    outDir: "../tokenhub_api_service/static/ui",
    emptyOutDir: true
  },
  test: {
    environment: "jsdom",
    globals: true
  }
});
