import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { compress } from './compress.js'
import { inlinable } from './inlining.js'

// this config is an ES module, where __dirname does not exist
const here = (file) => fileURLToPath(new URL(file, import.meta.url))

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), compress()],
  build: {
    assetsInlineLimit: inlinable,
    rollupOptions: {
      output: {
        codeSplitting: {
          groups: [
            // shared with the browser source, which must not pull the dashboard in with it
            { name: 'preload', test: /vite\/(preload-helper|modulepreload-polyfill)/, priority: 4 },
            // the libraries change far less often than the pages: split, so an update
            // re-downloads her code and not react, the router and framer along with it
            { name: 'react', test: /node_modules[\\/](react|react-dom|scheduler|react-router|react-router-dom)[\\/]/, priority: 3 },
            { name: 'motion', test: /node_modules[\\/](framer-motion|motion-dom|motion-utils)[\\/]/, priority: 2 },
            // what every page is made of is one file: forty small ones are forty requests,
            // and a browser makes six at a time. Not the languages: only the one in use is sent
            { name: 'app', test: /node_modules[\\/]lucide-react[\\/]|[\\/]frontend[\\/]src[\\/](?!i18n[\\/](?!en\.)\w+\.json)(?:(?:lib|state|components|hooks|i18n)[\\/]|api\.js)/, priority: 1 },
          ],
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
