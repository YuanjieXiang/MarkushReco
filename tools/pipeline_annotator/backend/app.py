import asyncio
import logging
import os
import sys
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

# Path injection
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from markushreco.core.utils.system_limits import apply_system_resource_limits

apply_system_resource_limits()

try:
    from tools.pipeline_annotator.backend.adapters import CompoundAdapter, DocAdapter, MolAdapter, SeparatorAdapter
    from tools.pipeline_annotator.backend.deps import set_deps
    from tools.pipeline_annotator.backend.engine import PipelineEngine
    from tools.pipeline_annotator.backend.gpu_memory import clean_gpu_memory
    from tools.pipeline_annotator.backend.auth import auth_manager, extract_client_ip, extract_token
    from tools.pipeline_annotator.backend.routers import (
        auth_router,
        chem_router,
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
    from deps import set_deps
    from engine import PipelineEngine
    from gpu_memory import clean_gpu_memory
    from routers import (
        chem_router,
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

    # 2. Second-line defense: Remote guest read-only on mutating methods
    if request.method not in ("GET", "HEAD", "OPTIONS") and not request.url.path.startswith("/api/auth/"):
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
    return await call_next(request)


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
    max_workers=2,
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
app.include_router(sessions_router)
app.include_router(tasks_router)
app.include_router(chem_router)
app.include_router(markush_router)
app.include_router(system_router)
app.include_router(pipeline_ops_router)


@app.on_event("startup")
async def on_startup():
    loop = asyncio.get_event_loop()
    engine.set_loop(loop)
    try:
        fixed = storage.reconcile_unsettled_tasks()
        if fixed:
            log.info("Startup reconciliation: recovered %s unsettled running stages/tasks.", fixed)
    except Exception as e:
        log.warning("Startup reconciliation skipped: %s", e)
    log.info("PipelineAnnotator Backend initialized with GPUPriorityScheduler & Memory Guard.")


@app.on_event("shutdown")
def on_shutdown():
    log.info("PipelineAnnotator Backend shutting down...")
    try:
        from tools.pipeline_annotator.backend.pdf_utils import shutdown_pdf_render_executor
        shutdown_pdf_render_executor()
    except Exception:
        pass
    engine.shutdown()
    clean_gpu_memory()


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", 8788))
    log.info(f"Starting server on port {port}...")
    uvicorn.run("tools.pipeline_annotator.backend.app:app", host="127.0.0.1", port=port, reload=False)
