"""The brain API and the dashboard that drives it.

Every endpoint lives in `routers/`, one module per thing it is about. This file
is what is left over once they do: the app, who may talk to it, where the built
dashboard is served from, and the catch-all that hands everything else to the
single-page app.
"""

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from src.utils.logger import get_logger
from src.web import routers
from src.web.built import A_WHILE, BuiltFiles
from src.web.deps import frontend_path
from src.web.security.middleware import Enforcement, PolicyCORS
from src.web.security.outbound import Outbound

logger = get_logger("bea.web")

# no generated docs: they describe the whole api to whoever asks, and load scripts from a cdn
app = FastAPI(title="ProjectBEA Brain API", docs_url=None, redoc_url=None, openapi_url=None)

# the last one added is the outermost: every answer leaves through Outbound, CORS
# answers preflights and puts its headers on refusals, and one point enforces
app.add_middleware(Enforcement, router=app.router)
app.add_middleware(PolicyCORS)
app.add_middleware(Outbound)


@app.exception_handler(RequestValidationError)
async def invalid_request(_request: Request, error: RequestValidationError) -> JSONResponse:
    # without the input: a refused sign-in must not send the password back
    detail = [{key: value for key, value in problem.items() if key in ("type", "loc", "msg")}
              for problem in error.errors()]
    return JSONResponse({"detail": detail}, status_code=422)

# before the SPA catch-all below, which answers every GET registered after it
for router in routers.ALL:
    app.include_router(router)

# mount static files
if frontend_path.exists():
    app.mount("/assets", BuiltFiles(directory=str(frontend_path / "assets")), name="assets")
else:
    logger.warning(f"Frontend build not found at {frontend_path}. Run 'npm run build' in src/web/frontend.")


# what a browser gets while there are no pages to give it
NO_DASHBOARD = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Bea</title>
<h1>She is running, but her page is missing</h1>
<p>It is downloaded when she starts, and this time it could not be. Check the internet
connection, then turn her off and on again.</p>
<p>The reason is in <code>data/run/bea.log</code>, in her folder, or in the terminal she was
started from. <code>uv run bea --install-node</code> tries again.</p>"""


# --- SPA CATCH-ALL ROUTE ---

@app.get("/{full_path:path}")
async def catch_all(full_path: str):
    # verify api route mismatch
    if full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="API Endpoint not found")

    if not frontend_path.exists():
        return HTMLResponse(NO_DASHBOARD, status_code=503)

    # a real file in the build — the favicon, the icon the sidebar shows — must
    # not be answered with index.html just because it lives outside /assets
    if full_path:
        root = frontend_path.resolve()
        candidate = (root / full_path).resolve()
        if candidate.is_file() and candidate.is_relative_to(root):
            # a page names the files of its own build, so it is always asked for again
            fresh = None if candidate.suffix == ".html" else {"Cache-Control": A_WHILE}
            return FileResponse(candidate, headers=fresh)

    return FileResponse(frontend_path / "index.html")
