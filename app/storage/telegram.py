from app.storage.bot_api import BotAPIStorage


class TelegramStorage(BotAPIStorage):
    name = 'telegram'
    origin = 'https://api.telegram.org'
