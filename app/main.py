"""FastAPI entrypoint for VISION Core v0.1."""

from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import __version__
from app.config import get_settings
from app.database import Base, SessionLocal, engine
from app.integrations.telegram.bot import build_telegram_application
from app.routes.api import public_router as api_public_router, router as api_router
from app.services.profile_service import get_or_create_profile
from app.services.source_init_service import initialize_source_registries

logger = logging.getLogger("vision.main")
APP_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(APP_DIR / "templates"))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Ensure tables exist (Alembic manages migrations in production; create_all is safe fallback)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        get_or_create_profile(db)
        initialize_source_registries(db)

    # Telegram polling is long-lived and must run on a persistent worker, not
    # inside a Vercel serverless invocation.
    telegram_app = None
    if not settings.is_vercel_runtime and settings.run_telegram_polling:
        telegram_app = build_telegram_application()
    if telegram_app is not None:
        await telegram_app.initialize()
        await telegram_app.start()
        if telegram_app.updater:
            await telegram_app.updater.start_polling(drop_pending_updates=True)
        logger.info("Telegram bot polling started.")

    try:
        yield
    finally:
        if telegram_app is not None:
            if telegram_app.updater and telegram_app.updater.running:
                await telegram_app.updater.stop()
            await telegram_app.stop()
            await telegram_app.shutdown()


settings = get_settings()
app = FastAPI(
    title=f"{settings.app_name} Personal Assistant",
    version=__version__,
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(APP_DIR / "static")), name="static")
app.include_router(api_public_router)
app.include_router(api_router)


@app.get("/", response_class=HTMLResponse)
def dashboard_home(request: Request):
    return templates.TemplateResponse(request=request, name="index.html")
