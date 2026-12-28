from __future__ import annotations

import re
from tortoise import Tortoise
from app.models import StoredObject, User


async def initialize_database(config):
    """Create new tables and upgrade the original MySQL object table in place."""
    await Tortoise.generate_schemas(safe=True)
    connection = Tortoise.get_connection('default')
    mysql = connection.capabilities.dialect == 'mysql'
    if mysql:
        column_rows = await connection.execute_query_dict('SHOW COLUMNS FROM `objects`')
        columns = {row['Field'] for row in column_rows}
        remote_type = next((row['Type'].lower() for row in column_rows if row['Field'] == 'remote_id'), '')
        if remote_type and remote_type != 'longtext':
            await connection.execute_query('ALTER TABLE `objects` MODIFY COLUMN `remote_id` LONGTEXT NOT NULL')
        if 'owner_id' not in columns:
            await connection.execute_query('ALTER TABLE `objects` ADD COLUMN `owner_id` CHAR(36) NULL')
        if 'bucket_id' not in columns:
            await connection.execute_query('ALTER TABLE `objects` ADD COLUMN `bucket_id` CHAR(36) NULL')
        if 'visibility' not in columns:
            await connection.execute_query("ALTER TABLE `objects` ADD COLUMN `visibility` VARCHAR(7) NOT NULL DEFAULT 'private'")
        if 'public_access' not in columns:
            await connection.execute_query("ALTER TABLE `objects` ADD COLUMN `public_access` VARCHAR(8) NOT NULL DEFAULT 'download'")
        if 'share_version' not in columns:
            await connection.execute_query('ALTER TABLE `objects` ADD COLUMN `share_version` INT NOT NULL DEFAULT 0')
        if 'deleting' not in columns:
            await connection.execute_query('ALTER TABLE `objects` ADD COLUMN `deleting` BOOL NOT NULL DEFAULT 0')
        if 'delete_message_ids' not in columns:
            await connection.execute_query('ALTER TABLE `objects` ADD COLUMN `delete_message_ids` JSON NULL')
        if 'remote_chat_id' not in columns:
            await connection.execute_query('ALTER TABLE `objects` ADD COLUMN `remote_chat_id` VARCHAR(255) NULL')
        if 'starred' not in columns:
            await connection.execute_query('ALTER TABLE `objects` ADD COLUMN `starred` BOOL NOT NULL DEFAULT 0')
        if 'trashed_at' not in columns:
            await connection.execute_query('ALTER TABLE `objects` ADD COLUMN `trashed_at` DATETIME(6) NULL')
        if 'opened_at' not in columns:
            await connection.execute_query('ALTER TABLE `objects` ADD COLUMN `opened_at` DATETIME(6) NULL')
        user_columns = await connection.execute_query_dict('SHOW COLUMNS FROM `users`')
        if not any(row['Field'] == 'token_version' for row in user_columns):
            await connection.execute_query('ALTER TABLE `users` ADD COLUMN `token_version` INT NOT NULL DEFAULT 0')

    from app.security import hash_password
    admin = await User.filter(is_admin=True).order_by('created_at').first()
    if admin is None:
        if config.admin_password is None:
            raise RuntimeError('First startup requires ADMIN_USERNAME and ADMIN_PASSWORD (12-128 characters)')
        if await User.filter(username=config.admin_username).exists():
            raise RuntimeError('Bootstrap admin username already belongs to a registered user; choose another ADMIN_USERNAME')
        admin = await User.create(username=config.admin_username,
                                  password_hash=await hash_password(config.admin_password.get_secret_value()),
                                  status='approved', is_admin=True)
    # Approval is no longer part of registration. Release accounts waiting
    # under the previous policy while preserving rejected/suspended accounts.
    await User.filter(status='pending').update(status='approved')
    await StoredObject.filter(owner_id=None).update(owner_id=admin.id)
    # Only backfill legacy objects; don't recreate a bucket deliberately renamed/deleted by its owner.
    from app.api.buckets import default_bucket
    async for user in User.all():
        if await StoredObject.filter(owner_id=user.id, bucket_id=None).exists():
            bucket = await default_bucket(user)
            await StoredObject.filter(owner_id=user.id, bucket_id=None).update(bucket_id=bucket.id)

    if mysql:
        # Existing object URLs were persisted when the service used the old host.
        # Rewrite only that exact origin; object IDs and paths remain unchanged.
        old_origin = 'https://telehost.borna-dev.ir/'
        new_origin = config.public_base_url.rstrip('/') + '/'
        if new_origin == 'https://drive.borna-dev.ir/':
            await connection.execute_query(
                'UPDATE `objects` SET `download_url` = REPLACE(`download_url`, %s, %s) '
                'WHERE `download_url` LIKE %s',
                [old_origin, new_origin, old_origin + '%'])
        indexes = await connection.execute_query_dict('SHOW INDEX FROM `objects`')
        grouped = {}
        for row in indexes:
            if row['Non_unique'] == 0:
                grouped.setdefault(row['Key_name'], []).append((row['Seq_in_index'], row['Column_name']))
        unique_columns = {name: [column for _, column in sorted(columns)] for name, columns in grouped.items()}
        if not any(row['Column_name'] == 'owner_id' and row['Seq_in_index'] == 1 and row['Non_unique'] == 1 for row in indexes):
            await connection.execute_query('ALTER TABLE `objects` ADD INDEX `idx_objects_owner` (`owner_id`)')
        if ['bucket_id', 'key'] not in unique_columns.values():
            await connection.execute_query('ALTER TABLE `objects` ADD UNIQUE INDEX `uid_objects_bucket_key` (`bucket_id`, `key`)')
        # The bucket already identifies its owner, keeping this index within MySQL's byte limit.
        for name, columns in unique_columns.items():
            if columns in (['key'], ['owner_id', 'key']):
                if not re.fullmatch(r'[A-Za-z0-9_]+', name):
                    raise RuntimeError('Unexpected legacy index name; migrate it manually')
                await connection.execute_query(f'ALTER TABLE `objects` DROP INDEX `{name}`')
        foreign_keys = await connection.execute_query_dict(
            "SELECT CONSTRAINT_NAME FROM information_schema.KEY_COLUMN_USAGE "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'objects' "
            "AND COLUMN_NAME = 'bucket_id' AND REFERENCED_TABLE_NAME = 'buckets'")
        if not foreign_keys:
            await connection.execute_query(
                'ALTER TABLE `objects` ADD CONSTRAINT `fk_objects_bucket` '
                'FOREIGN KEY (`bucket_id`) REFERENCES `buckets` (`id`) ON DELETE RESTRICT')
