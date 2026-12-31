import { defineConfig, searchForWorkspaceRoot } from "vite";
import react from "@vitejs/plugin-react-swc";
import path from "node:path";
import model from "../config/ver002_model.json";

const urdf = path.resolve(__dirname, "..", model.urdf);

const atomManualDir = path.resolve(__dirname, "../atom-rt/docs/field-manual");

export default defineConfig({
  plugins: [react()],
  define: { __VER002_MODEL__: JSON.stringify(model.model_id) },
  resolve: {
    alias: [
      { find: "@", replacement: path.resolve(__dirname, "src") },
      { find: /^ver002-urdf(?=\?raw$)/, replacement: urdf },
    ],
  },
  // 現場手帳の Markdown は robotics-hub の外（atom-rt）にある。
  server: {
    fs: {
      allow: [searchForWorkspaceRoot(process.cwd()), atomManualDir,
        path.dirname(urdf),
      ],
    },
  },
});
