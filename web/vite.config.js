import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { viteSingleFile } from "vite-plugin-singlefile";

// One self-contained HTML file, so the page opens from disk with no server.
export default defineConfig({ plugins: [react(), viteSingleFile()] });
