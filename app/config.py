from __future__ import annotations

from typing import Literal, Optional
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore', hide_input_in_errors=True)
    storage_backend: Literal['telegram', 'bale'] = 'telegram'
    bot_token: SecretStr
    chat_id: str = Field(min_length=1)
    bot_proxy_url: Optional[SecretStr] = None
    # Optional credentials for reading files from a previous backend.
    telegram_bot_token: Optional[SecretStr] = None
    telegram_proxy_url: Optional[SecretStr] = None
    telegram_chat_id: Optional[str] = None
    bale_bot_token: Optional[SecretStr] = None
    bale_chat_id: Optional[str] = None
    bale_proxy_url: Optional[SecretStr] = None
    # Explicit, verified original destinations for files uploaded before chat IDs were recorded.
    legacy_delete_telegram_chat_id: Optional[str] = Field(default=None, pattern=r'^-?[0-9]+$')
    legacy_delete_bale_chat_id: Optional[str] = Field(default=None, pattern=r'^-?[0-9]+$')
    admin_username: str = Field(default='admin', pattern=r'^[a-z0-9_]{3,64}$')
    admin_password: Optional[SecretStr] = None
    jwt_secret_key: SecretStr = Field(min_length=32)
    access_token_expire_minutes: int = Field(default=1440, ge=1, le=43200)
    public_base_url: str = 'http://localhost:8000'
    database_url: str
    max_file_bytes: int = Field(default=5_000_000_000, gt=0, le=5_000_000_000)
    host: str = '127.0.0.1'
    port: int = 8000

    @field_validator('bot_proxy_url', 'telegram_proxy_url', 'bale_proxy_url')
    @classmethod
    def validate_proxy(cls, value):
        if value is not None:
            from urllib.parse import urlsplit
            parsed = urlsplit(value.get_secret_value())
            if parsed.scheme not in ('http', 'https') or not parsed.hostname:
                raise ValueError('Use an HTTP(S) proxy URL')
        return value

    @field_validator('admin_password')
    @classmethod
    def validate_admin_password(cls, value):
        if value is not None and not 12 <= len(value.get_secret_value()) <= 128:
            raise ValueError('ADMIN_PASSWORD must contain 12 to 128 characters')
        return value

    @model_validator(mode='after')
    def validate_bot_credentials(self):
        if not self.bot_token.get_secret_value().strip() or not self.chat_id.strip():
            raise ValueError('BOT_TOKEN and CHAT_ID must not be empty')
        return self
