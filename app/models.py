from __future__ import annotations

from tortoise import fields, models


class StoredObject(models.Model):
    id = fields.UUIDField(primary_key=True)
    key = fields.CharField(max_length=700, unique=True)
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
