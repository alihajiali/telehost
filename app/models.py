from __future__ import annotations

from tortoise import fields, models


class Bucket(models.Model):
    id = fields.UUIDField(primary_key=True)
    owner_id = fields.UUIDField(index=True)
    name = fields.CharField(max_length=63)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = 'buckets'
        unique_together = (('owner_id', 'name'),)


class StoredObject(models.Model):
    id = fields.UUIDField(primary_key=True)
    owner_id = fields.UUIDField(null=True, index=True)
    bucket = fields.ForeignKeyField('models.Bucket', related_name='objects', null=True, on_delete=fields.RESTRICT)
    visibility = fields.CharField(max_length=7, default='private')
    public_access = fields.CharField(max_length=8, default='download')
    share_version = fields.IntField(default=0)
    deleting = fields.BooleanField(default=False)
    starred = fields.BooleanField(default=False)
    trashed_at = fields.DatetimeField(null=True)
    opened_at = fields.DatetimeField(null=True)
    delete_message_ids = fields.JSONField(null=True)
    key = fields.CharField(max_length=700)
    filename = fields.CharField(max_length=255)
    content_type = fields.CharField(max_length=255)
    size = fields.BigIntField()
    sha256 = fields.CharField(max_length=64)
    backend = fields.CharField(max_length=32, default='telegram')
    remote_id = fields.TextField()
    remote_message_id = fields.BigIntField()
    remote_chat_id = fields.CharField(max_length=255, null=True)
    download_url = fields.TextField()
    created_at = fields.DatetimeField(auto_now_add=True)

    @property
    def public_url(self):
        if self.visibility != 'public' or self.trashed_at or self.deleting:
            return None
        path = f'/public/{self.id}' + ('/preview' if self.public_access == 'preview' else '')
        return self.download_url.split('/api/v1/objects/')[0].rstrip('/') + path

    class Meta:
        table = 'objects'
        unique_together = (('bucket', 'key'),)


class User(models.Model):
    id = fields.UUIDField(primary_key=True)
    username = fields.CharField(max_length=64, unique=True)
    password_hash = fields.CharField(max_length=255)
    status = fields.CharField(max_length=16, default='approved', index=True)
    is_admin = fields.BooleanField(default=False)
    token_version = fields.IntField(default=0)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = 'users'


class Folder(models.Model):
    id = fields.UUIDField(primary_key=True)
    owner_id = fields.UUIDField(index=True)
    bucket = fields.ForeignKeyField('models.Bucket', related_name='folders', on_delete=fields.CASCADE)
    prefix = fields.CharField(max_length=698)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = 'folders'
        unique_together = (('bucket', 'prefix'),)
