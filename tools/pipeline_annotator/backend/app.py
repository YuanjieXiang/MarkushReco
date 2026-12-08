import asyncio
import logging
import os
import sys
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

# Path injection
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from markushreco.core.utils.system_limits import apply_system_resource_limits
from markushreco.core.assets import AssetError

apply_system_resource_limits()

try:
    from tools.pipeline_annotator.backend.adapters import CompoundAdapter, DocAdapter, MolAdapter, SeparatorAdapter
    from tools.pipeline_annotator.backend.confirm_guard import ConfirmationRejected
    from tools.pipeline_annotator.backend.deps import set_deps
    from tools.pipeline_annotator.backend.engine import PipelineEngine
    from tools.pipeline_annotator.backend.gpu_memory import clean_gpu_memory
    from tools.pipeline_annotator.backend.auth import auth_manager, extract_client_ip, extract_token
    from tools.pipeline_annotator.backend.routers import (
        auth_router,
        chem_router,
        demo_router,
        markush_router,
        pipeline_ops_router,
        sessions_router,
        system_router,
        tasks_router,
    )
    from tools.pipeline_annotator.backend.routers.chem import validate_valence_api
    from tools.pipeline_annotator.backend.routers.system import event_stream
    from tools.pipeline_annotator.backend.storage import StorageManager
except ImportError:
    from adapters import CompoundAdapter, DocAdapter, MolAdapter, SeparatorAdapter
    from confirm_guard import ConfirmationRejected
    from deps import set_deps
    from engine import PipelineEngine
    from gpu_memory import clean_gpu_memory
    from routers import (
        chem_router,
        demo_router,
        markush_router,
        pipeline_ops_router,
        sessions_router,
        system_router,
        tasks_router,
    )
    from routers.chem import validate_valence_api
    from routers.system import event_stream
    from storage import StorageManager

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("pipeline_annotator")

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(
    title="MarkushReco Pipeline Annotator Backend",
    description="Interactive Pipeline Annotator Workbench & Real-time Combinatorial Review Backend",
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def gatekeeper_middleware(request: Request, call_next):
    """Enforce subnet whitelisting and guest read-only role on mutating methods."""
    client_ip = extract_client_ip(request)

    # 1. First-line defense: Lab Subnet / IP Whitelist Check
    if not auth_manager.is_ip_allowed(client_ip):
        log.warning("Blocked connection from unauthorized IP %s (not in allowed lab subnets)", client_ip)
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={
                "success": False,
                "detail": f"Access denied: IP {client_ip} is not in the allowed lab subnets.",
                "role": "forbidden",
            },
        )

    # 2. Second-line defense: Remote guest read-only on mutating methods (exempting public demo endpoints)
    if (
        request.method not in ("GET", "HEAD", "OPTIONS")
        and not request.url.path.startswith("/api/auth/")
        and not request.url.path.startswith("/api/demo/")
        and not request.url.path.startswith("/api/calc-smiles")
        and not request.url.path.startswith("/api/chem/")
    ):
        token = extract_token(request)
        if not auth_manager.is_operator(client_ip, token):
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={
                    "success": False,
                    "detail": "Guest mode is read-only. Please log in as an operator to make modifications.",
                    "role": "guest",
                },
            )
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/js/") or path.startswith("/css/") or path in ("/", "/index.html"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Intercept request validation errors and provide clear user messages."""
    errors = exc.errors()
    msg_parts = []
    for err in errors:
        loc = ".".join(str(l) for l in err.get("loc", []) if l != "body")
        msg = err.get("msg", "Invalid parameter")
        msg_parts.append(f"{loc}: {msg}" if loc else msg)
    summary_msg = "; ".join(msg_parts) or "Invalid request parameters"
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"success": False, "detail": summary_msg, "errors": errors},
    )


@app.exception_handler(ConfirmationRejected)
async def confirmation_rejected_handler(request: Request, exc: ConfirmationRejected):
    """A confirm request tried to freeze data the stage never produced."""
    log.warning(f"Confirmation rejected on {request.url.path}: {exc}")
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"success": False, "detail": str(exc), "path": request.url.path},
    )

@app.exception_handler(AssetError)
async def asset_error_handler(request: Request, exc: AssetError):
    """Intercept missing model or dependency errors and return structured diagnostic JSON."""
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "success": False,
            "error": "AssetMissingError",
            "code": getattr(exc, "payload", {}).get("code", "ASSET_MISSING"),
            "detail": str(exc),
            "payload": getattr(exc, "payload", {}),
        },
    )


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Fallback handler to ensure structured JSON responses on unhandled exceptions."""
    log.exception(f"Unhandled server error on {request.method} {request.url.path}: {exc}")
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "success": False,
            "detail": f"Internal server error: {str(exc)}",
            "path": request.url.path,
        },
    )


# Initialize core singletons
storage = StorageManager()
engine = PipelineEngine(
    storage=storage,
    max_workers=1,
    separator_adapter=SeparatorAdapter(),
    mol_adapter=MolAdapter(),
    doc_adapter=DocAdapter(),
    compound_adapter=CompoundAdapter(),
)
doc_adapter = engine.doc_adapter

# Register dependencies
set_deps(storage, engine, doc_adapter)

# Mount routers模块
app.include_router(auth_router)
app.include_router(demo_router)
app.include_router(sessions_router)
app.include_router(tasks_router)
app.include_router(chem_router)
app.include_router(markush_router)
app.include_router(system_router)
app.include_router(pipeline_ops_router)


@app.on_event("startup")
async def on_startup():
    from markushreco.core.dependency_check import ensure_core_dependencies

    ensure_core_dependencies()
    loop = asyncio.get_event_loop()
    engine.set_loop(loop)
    from tools.pipeline_annotator.backend.adapters_impl.doc_pipeline import log_doc_pipeline_selection

    log_doc_pipeline_selection()
    try:
        fixed = storage.reconcile_unsettled_tasks()
        if fixed:
            log.info("Startup reconciliation: recovered %s unsettled running stages/tasks.", fixed)
    except Exception as e:
        log.warning("Startup reconciliation skipped: %s", e)
    try:
        storage.reopen_unproduced_doc_confirmations()
    except Exception as e:
        log.warning("Doc confirmation reconciliation skipped: %s", e)
    try:
        storage.strip_legacy_table_links()
    except Exception as e:
        log.warning("Legacy table-link cleanup skipped: %s", e)
    try:
        storage.strip_retired_text_links()
    except Exception as e:
        log.warning("Retired label-link cleanup skipped: %s", e)
    try:
        storage.relink_stored_doc_tables()
    except Exception as e:
        log.warning("Table relink skipped: %s", e)
    try:
        storage.rebind_stored_doc_labels()
    except Exception as e:
        log.warning("Label rebind skipped: %s", e)
    try:
        from tools.pipeline_annotator.backend.demo_service import warmup_models_async
        warmup_models_async()
    except Exception as e:
        log.warning("Demo model background warmup skipped: %s", e)
    log.info("PipelineAnnotator Backend initialized with GPUPriorityScheduler & Memory Guard.")


@app.on_event("shutdown")
def on_shutdown():
    log.info("PipelineAnnotator Backend shutting down...")
    try:
        from tools.pipeline_annotator.backend.pdf_utils import shutdown_pdf_render_executor
        shutdown_pdf_render_executor()
    except Exception:
        pass
    try:
        if hasattr(engine, "executor") and engine.executor:
            engine.executor.shutdown(wait=False, cancel_futures=True)
        if hasattr(engine, "cpu_executor") and engine.cpu_executor:
            engine.cpu_executor.shutdown(wait=False, cancel_futures=True)
    except Exception:
        pass
    engine.shutdown()
    clean_gpu_memory()


@app.get("/demo")
def serve_demo_portal():
    demo_html = FRONTEND_DIR / "demo.html"
    if demo_html.exists():
        return FileResponse(demo_html, media_type="text/html")
    return FileResponse(FRONTEND_DIR / "index.html", media_type="text/html")


def resolve_landing_page(request: Request) -> str:
    """
    Pick the landing page for a bare ``/`` visit.

    Remote visitors land on the read-only guest demo portal; the physically local
    operator lands straight on the full workbench. The demo portal itself exposes a
    "Workbench" link, so a remote operator can still reach the editing UI afterwards.
    """
    return "/index.html" if auth_manager.is_localhost(extract_client_ip(request)) else "/demo"


@app.get("/", include_in_schema=False)
def serve_root(request: Request):
    """
    Serve the landing page for the root path.

    This must stay registered *before* the catch-all ``StaticFiles`` mount below,
    which would otherwise swallow ``/`` and always return ``index.html``.
    """
    landing = resolve_landing_page(request)
    target = FRONTEND_DIR / Path(landing).name
    if target.exists():
        return FileResponse(target, media_type="text/html")
    return RedirectResponse(landing, status_code=status.HTTP_307_TEMPORARY_REDIRECT)


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", 8788))
    log.info(f"Starting server on port {port}...")
    uvicorn.run("tools.pipeline_annotator.backend.app:app", host="127.0.0.1", port=port, reload=False)
