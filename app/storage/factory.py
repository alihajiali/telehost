from app.storage.bale import BaleStorage
from app.storage.telegram import TelegramStorage


def create_storages(session, settings):
    backends = {}
    for backend in (TelegramStorage, BaleStorage):
        name = backend.name
        if name == settings.storage_backend:
            token = settings.bot_token
            chat_id = settings.chat_id
            proxy = settings.bot_proxy_url
        else:
            # Keep old files readable when optional legacy credentials remain.
            token = getattr(settings, f'{name}_bot_token')
            chat_id = getattr(settings, f'{name}_chat_id')
            proxy = getattr(settings, f'{name}_proxy_url')
        if token and token.get_secret_value().strip() and chat_id and chat_id.strip():
            backends[name] = backend(session, token.get_secret_value(), chat_id,
                                     proxy.get_secret_value() if proxy else None)
    return backends
