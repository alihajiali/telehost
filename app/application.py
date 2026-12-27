from __future__ import annotations
from typing import Optional

from contextlib import asynccontextmanager

import aiohttp
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from tortoise import Tortoise

from app.api.objects import router
from app.api.auth import router as auth_router, admin_router
from app.api.buckets import router as buckets_router
from app.api.shares import router as shares_router
from app.database import initialize_database
from app.config import Settings
from app.storage.base import StorageError
from app.storage.factory import create_storages


def create_app(settings: Optional[Settings] = None, storage=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        config = settings or Settings()
        app.state.settings = config
        await Tortoise.init(db_url=config.database_url, modules={'models': ['app.models']})
        try:
            await initialize_database(config)
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=300, connect=30)) as session:
                app.state.storages = create_storages(session, config)
                if storage is not None:
                    app.state.storages[config.storage_backend] = storage
                app.state.storage = app.state.storages[config.storage_backend]
                yield
        finally:
            await Tortoise.close_connections()

    app = FastAPI(title='Telehost', version='0.1.0', lifespan=lifespan)
    app.include_router(auth_router)
    app.include_router(admin_router)
    app.include_router(router)
    app.include_router(buckets_router)
    app.include_router(shares_router)
    from app.web import router as web_router
    app.include_router(web_router)
    app.mount('/static', StaticFiles(directory=Path(__file__).parent / 'static'), name='static')

    @app.get('/health', include_in_schema=False)
    async def health():
        connection = Tortoise.get_connection('default')
        await connection.execute_query('SELECT 1')
        return {'status': 'ok'}

    @app.exception_handler(StorageError)
    async def storage_error(request: Request, exc: StorageError):
        return JSONResponse(status_code=502, content={'detail': str(exc)})

    return app
