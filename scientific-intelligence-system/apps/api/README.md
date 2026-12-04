# apps/api — API entry point

The API has no code of its own: the ASGI application is built by the factory
`sis.api.app:create_app` in `backend/sis/api/`. This folder exists to hold deployment
artefacts (process definitions, container files, runtime settings) when they are needed.

Run locally from the repository root:

```powershell
python -m uvicorn sis.api.app:create_app --factory --app-dir backend
```

Interactive documentation: `http://127.0.0.1:8000/docs` · OpenAPI: `/openapi.json`

Set `SIS_API_KEYS` first; without it every protected route returns 503 by design.
