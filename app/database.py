from __future__ import annotations

import re
from tortoise import Tortoise
from app.models import StoredObject, User


async def initialize_database(config):
    """Create new tables and upgrade the original MySQL object table in place."""
    await Tortoise.generate_schemas(safe=True)
    connection = Tortoise.get_connection('default')
    if connection.capabilities.dialect == 'mysql':
        columns = await connection.execute_query_dict('SHOW COLUMNS FROM `objects`')
        if not any(row['Field'] == 'owner_id' for row in columns):
            await connection.execute_query('ALTER TABLE `objects` ADD COLUMN `owner_id` CHAR(36) NULL')
        indexes = await connection.execute_query_dict('SHOW INDEX FROM `objects`')
        grouped = {}
        for row in indexes:
            if row['Non_unique'] == 0:
                grouped.setdefault(row['Key_name'], []).append((row['Seq_in_index'], row['Column_name']))
        unique_columns = {name: [column for _, column in sorted(columns)] for name, columns in grouped.items()}
        if ['owner_id', 'key'] not in unique_columns.values():
            await connection.execute_query('ALTER TABLE `objects` ADD UNIQUE INDEX `uid_objects_owner_key` (`owner_id`, `key`)')
        for name, columns in unique_columns.items():
            if columns == ['key']:
                if not re.fullmatch(r'[A-Za-z0-9_]+', name):
                    raise RuntimeError('Unexpected legacy index name; migrate it manually')
                await connection.execute_query(f'ALTER TABLE `objects` DROP INDEX `{name}`')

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
    await StoredObject.filter(owner_id=None).update(owner_id=admin.id)
