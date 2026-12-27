"""Read the remote message IDs for single and chunked objects."""
import json
from app.storage.base import StorageError

MANIFEST_PREFIX = 'telehost:chunks:v1:'


def object_message_ids(remote_id, message_id):
    if not remote_id.startswith(MANIFEST_PREFIX):
        return [message_id]
    try:
        parts = json.loads(remote_id[len(MANIFEST_PREFIX):])
        if not isinstance(parts, list) or not parts:
            raise ValueError
        ids = []
        for part in parts:
            if not isinstance(part, dict) or type(part.get('message_id')) is not int or part['message_id'] <= 0:
                raise ValueError
            ids.append(part['message_id'])
        return list(dict.fromkeys(ids))
    except (ValueError, TypeError) as exc:
        raise StorageError('Invalid file part manifest; cannot safely delete remote messages') from exc
