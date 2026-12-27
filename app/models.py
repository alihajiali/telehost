from __future__ import annotations

from tortoise import fields, models


class StoredObject(models.Model):
    id = fields.UUIDField(primary_key=True)
    owner_id = fields.UUIDField(null=True, index=True)
    key = fields.CharField(max_length=700)
    filename = fields.CharField(max_length=255)
    content_type = fields.CharField(max_length=255)
    size = fields.BigIntField()
    sha256 = fields.CharField(max_length=64)
    backend = fields.CharField(max_length=32, default='telegram')
    remote_id = fields.TextField()
    remote_message_id = fields.BigIntField()
    download_url = fields.TextField()
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = 'objects'
        unique_together = (('owner_id', 'key'),)


class User(models.Model):
    id = fields.UUIDField(primary_key=True)
    username = fields.CharField(max_length=64, unique=True)
    password_hash = fields.CharField(max_length=255)
    status = fields.CharField(max_length=16, default='pending', index=True)
    is_admin = fields.BooleanField(default=False)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = 'users'


class AccessToken(models.Model):
    id = fields.IntField(primary_key=True)
    digest = fields.CharField(max_length=64, unique=True)
    user = fields.ForeignKeyField('models.User', related_name='tokens', on_delete=fields.CASCADE)
    expires_at = fields.DatetimeField(index=True)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = 'access_tokens'
