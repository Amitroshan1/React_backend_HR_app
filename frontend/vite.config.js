import { randomUUID } from 'node:crypto'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const version = randomUUID()

const versionManifest = {
  name: 'app-version-manifest',
  apply: 'build',
  generateBundle() {
    this.emitFile({ type: 'asset', fileName: 'version.json', source: JSON.stringify({ version }) + '\n' })
  },
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), versionManifest],
  define: { __APP_VERSION__: JSON.stringify(version) },
  // If deploying to a subpath (e.g. /app/), set base: '/app/'
  base: '/',
  build: {
    assetsDir: 'assets',
    cssCodeSplit: true,
    sourcemap: false,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes("node_modules")) return;
          if (id.includes("react-router") || id.includes("react-dom") || /node_modules[/\\]react[/\\]/.test(id)) {
            return "react";
          }
          if (id.includes("lucide-react") || id.includes("react-icons") || id.includes("@heroicons")) {
            return "icons";
          }
        },
      },
    },
  },
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:5000',
      '/select_role': 'http://127.0.0.1:5000',
      '/static': 'http://127.0.0.1:5000',
    },
  },
})
