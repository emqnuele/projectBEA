import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { inlinable } from './inlining.js'

// this config is an ES module, where __dirname does not exist
const here = (file) => fileURLToPath(new URL(file, import.meta.url))

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  build: {
    assetsInlineLimit: inlinable,
    rollupOptions: {
      output: {
        // the libraries change far less often than the pages: split, so an update
        // re-downloads her code and not react, the router and framer along with it
        manualChunks: (id) => {
          if (!id.includes('node_modules')) return undefined
          if (/node_modules\/(react|react-dom|scheduler|react-router|react-router-dom)\//.test(id)) return 'react'
          if (/node_modules\/(framer-motion|motion-dom|motion-utils)\//.test(id)) return 'motion'
          return undefined
        },
      },
      // two entry points, not one app with a route: the OBS browser source runs
      // for a whole stream and must not carry React, the router or the dashboard
      input: {
        main: here('./index.html'),
        stage: here('./stage.html'),
      },
    },
  },
})
