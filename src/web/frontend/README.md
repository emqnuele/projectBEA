# ProjectBEA dashboard

The React + Vite single-page app the engine serves, plus the OBS browser source
(`stage.html`). Needs Node 22.12 or newer.

```bash
npm ci
npm run dev      # vite on :5173, talking to the engine on :8000
npm test
npm run lint
npm run build    # emits dist/, which the engine serves
```

Screens, file layout and design rules: [docs/web/frontend.md](../../../docs/web/frontend.md).
The API it talks to: [docs/web/api.md](../../../docs/web/api.md).
