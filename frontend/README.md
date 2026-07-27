# Frontend

React 18 + Vite + Tailwind, with React Flow for the interactive diagrams.

```bash
npm install
npm run dev        # http://localhost:5173, proxying /api to :8000
```

The dev server proxies `/api` to `http://127.0.0.1:8000`, so the browser sees a
single origin and the session cookie stays first-party. Point it elsewhere with
`VITE_API_TARGET`, or build against a different API root with `VITE_API_BASE`.

The target is `127.0.0.1` and not `localhost` deliberately. Node resolves
`localhost` to `::1` first while uvicorn binds IPv4 only, so on a machine where
something else holds `[::1]:8000` — WSL and Docker Desktop both do on Windows —
the proxy silently reaches that instead and every `/api` call fails with a bare
500 that leaves no trace in the backend log.

## Pages

| Page | What it does |
| --- | --- |
| **Connect** | Upload a DDL file or a service-account key, pick project / dataset / tables, introspect |
| **Glossary** | Upload CSV/Excel/JSON, add terms by hand, or push via the API; searchable table with a domain filter |
| **Models** | PDM / LDM / CDM tabs, "Generate all models" with per-step progress, profiling findings |
| **Export** | Per-model JSON / YAML / Mermaid preview and download, PDF, and a ZIP of everything |

## Diagrams

Each model is shown two ways, because neither replaces the other:

- **Interactive** — React Flow, with dagre layout, crow's-foot markers, minimap,
  and a detail sidebar showing the full attribute list for the selected entity.
  Entity cards show the first few attributes only; a card that shows all thirty
  cannot be read at the zoom where the relationships are visible.
- **Reference** — the server-rendered SVG from `/api/charts/{model}`, laid out to
  match the supplied reference diagrams. This is the one to put in a document.

Colour follows the stage throughout: physical blue, logical green, conceptual amber.

## End-to-end test

`e2e/smoke.mjs` drives the whole pipeline through a real browser and fails on any
console error, failed request, or wrong node/edge count.

```bash
npm install --no-save playwright        # not a dependency; pulls a browser
(cd ../backend && source .venv/bin/activate && uvicorn main:app --port 8000) &
npm run dev &
node e2e/smoke.mjs                      # CHROMIUM_PATH=… to use an existing browser
```

On Windows, activate with `.\.venv\Scripts\Activate.ps1` and start each server in
its own shell — PowerShell has no `&` job-control operator.
