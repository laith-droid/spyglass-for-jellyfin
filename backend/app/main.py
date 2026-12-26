from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import background, setup_store
from app.api import (
    admin,
    announcements,
    auth,
    deck,
    device,
    estimate,
    events,
    health,
    img,
    locker,
    push,
    recommendations,
    requests,
    search,
    season_asks,
    seerr,
    setup,
    space,
    tickets,
    usage,
)
from app.config import settings
from app.db import init_db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Create or upgrade the SQLite database before serving requests.
    init_db(settings.database_path)
    # What the setup wizard saved fills in whatever the environment leaves empty.
    setup_store.load()
    if setup_store.needed():
        setup.wizard.announce()
    else:
        background.start()
    yield
    await background.stop()


app = FastAPI(title="Spyglass", docs_url="/api/docs", openapi_url="/api/openapi.json", lifespan=lifespan)
app.include_router(health.router, prefix="/api")
app.include_router(setup.router, prefix="/api")
app.include_router(auth.router, prefix="/api")
app.include_router(device.router, prefix="/api")
app.include_router(usage.router, prefix="/api")
app.include_router(deck.router, prefix="/api")
app.include_router(estimate.router, prefix="/api")
app.include_router(search.router, prefix="/api")
app.include_router(img.router, prefix="/api")
app.include_router(requests.router, prefix="/api")
app.include_router(recommendations.router, prefix="/api")
app.include_router(locker.router, prefix="/api")
app.include_router(announcements.router, prefix="/api")
app.include_router(tickets.router, prefix="/api")
app.include_router(space.router, prefix="/api")
app.include_router(events.router, prefix="/api")
app.include_router(push.router, prefix="/api")
app.include_router(admin.router, prefix="/api")
app.include_router(seerr.router, prefix="/api")
app.include_router(season_asks.router, prefix="/api")

# The compiled PWA. Mounted last so /api/* always wins.
if settings.static_dir.is_dir():
    app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="ui")
