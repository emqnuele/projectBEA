"""The brain API and the dashboard that drives it.

Every endpoint lives in `routers/`, one module per thing it is about. This file
is what is left over once they do: the app, who may talk to it, where the built
dashboard is served from, and the catch-all that hands everything else to the
single-page app.
"""

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.utils.logger import get_logger
from src.web import routers
from src.web.deps import frontend_path
from src.web.security.middleware import Enforcement, PolicyCORS

logger = get_logger("bea.web")

app = FastAPI(title="ProjectBEA Brain API")

# the last one added is the outermost: CORS answers preflights and puts its
# headers on refusals, everything else passes the one enforcement point
app.add_middleware(Enforcement, router=app.router)
app.add_middleware(PolicyCORS)

# before the SPA catch-all below, which answers every GET registered after it
for router in routers.ALL:
    app.include_router(router)

# mount static files
if frontend_path.exists():
    app.mount("/assets", StaticFiles(directory=str(frontend_path / "assets")), name="assets")
else:
    logger.warning(f"Frontend build not found at {frontend_path}. Run 'npm run build' in src/web/frontend.")


# --- SPA CATCH-ALL ROUTE ---

@app.get("/{full_path:path}")
async def catch_all(full_path: str):
    # verify api route mismatch
    if full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="API Endpoint not found")

    if not frontend_path.exists():
        return {"error": "Frontend not found"}

    # a real file in the build — the favicon, the icon the sidebar shows — must
    # not be answered with index.html just because it lives outside /assets
    if full_path:
        root = frontend_path.resolve()
        candidate = (root / full_path).resolve()
        if candidate.is_file() and candidate.is_relative_to(root):
            return FileResponse(candidate)

    return FileResponse(frontend_path / "index.html")
