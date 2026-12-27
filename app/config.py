from __future__ import annotations

from typing import Optional
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    telegram_bot_token: SecretStr
    telegram_proxy_url: Optional[SecretStr] = None
    telegram_chat_id: str
    admin_username: str = Field(default='admin', pattern=r'^[a-z0-9_]{3,64}$')
    admin_password: Optional[SecretStr] = None
    access_token_expire_minutes: int = Field(default=1440, ge=1, le=43200)
    public_base_url: str = 'http://localhost:8000'
    database_url: str
    max_file_bytes: int = Field(default=20_000_000, gt=0, le=20_000_000)
    host: str = '127.0.0.1'
    port: int = 8000

    @field_validator('telegram_proxy_url')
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
