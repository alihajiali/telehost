from __future__ import annotations
from typing import Optional

from contextlib import asynccontextmanager

import aiohttp
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from tortoise import Tortoise

from app.api.objects import router
from app.config import Settings
from app.storage.base import StorageError
from app.storage.telegram import TelegramStorage


def create_app(settings: Optional[Settings] = None, storage=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        config = settings or Settings()
        if not config.api_key.get_secret_value():
            raise ValueError('API_KEY must not be empty')
        app.state.settings = config
        await Tortoise.init(db_url=config.database_url, modules={'models': ['app.models']})
        try:
            await Tortoise.generate_schemas(safe=True)
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=300, connect=30)) as session:
                app.state.storage = storage or TelegramStorage(session, config.telegram_bot_token.get_secret_value(), config.telegram_chat_id, config.telegram_proxy_url.get_secret_value() if config.telegram_proxy_url else None)
                yield
        finally:
            await Tortoise.close_connections()

    app = FastAPI(title='Telehost', version='0.1.0', lifespan=lifespan)
    app.include_router(router)

    @app.get('/health', include_in_schema=False)
    async def health():
        connection = Tortoise.get_connection('default')
        await connection.execute_query('SELECT 1')
        return {'status': 'ok'}

    @app.exception_handler(StorageError)
    async def storage_error(request: Request, exc: StorageError):
        return JSONResponse(status_code=502, content={'detail': str(exc)})

    return app
