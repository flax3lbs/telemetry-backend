"""Application setup. Run with: uvicorn app.main:app"""

import logging
import os

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.repository import TelemetryRepository
from app.routes import router

logger = logging.getLogger(__name__)


def configure_logging() -> None:
    """Print this app's log messages, at the level set by LOG_LEVEL (default: INFO).

    Uvicorn sets up its own request log but not ours. Only the "app" loggers follow
    LOG_LEVEL, so that DEBUG doesn't also turn on messages from every library.
    """
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("app").setLevel(os.getenv("LOG_LEVEL", "INFO").upper())


def handle_validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    """Return FastAPI's usual 422 body without echoing the rejected input.

    The echoed input can be NaN or Infinity, which are not valid JSON and would
    turn a validation error into a server error.
    """
    detail = [{key: item[key] for key in ("type", "loc", "msg")} for item in error.errors()]
    # Name the fields and problems, but not the rejected values, which could be anything.
    problems = "; ".join(f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in detail)
    logger.warning("Rejected %s %r: %s", request.method, request.url.path, problems)
    return JSONResponse({"detail": detail}, status_code=422)


def create_app() -> FastAPI:
    """Build an app with its own empty store, so that each test starts clean."""
    app = FastAPI(title="Satellite Telemetry API", version="1.0.0")
    app.state.repository = TelemetryRepository()
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    # Lets a dashboard served from another local port call the API during development.
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type"],
        # Browsers hide custom headers from scripts unless they are listed here.
        expose_headers=["X-Total-Count"],
    )
    app.include_router(router)
    return app


configure_logging()
app = create_app()
