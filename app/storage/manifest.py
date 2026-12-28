"""Read the remote message IDs for single and chunked objects."""
import json
from app.storage.base import StorageError

MANIFEST_PREFIX = 'telehost:chunks:v1:'
RANGE_MANIFEST_PREFIX = 'telehost:chunks:v2:'
BALE_ENCODED_PREFIX = 'telehost:bale:aes-ctr:v1:'


def object_message_ids(remote_id, message_id):
    if remote_id.startswith(BALE_ENCODED_PREFIX):
        try:
            key, nonce, remote_id = remote_id[len(BALE_ENCODED_PREFIX):].split(':', 2)
            if len(key) != 64 or len(nonce) != 32 or not remote_id:
                raise ValueError
            bytes.fromhex(key)
            bytes.fromhex(nonce)
        except ValueError as exc:
            raise StorageError('Invalid Bale encoded file manifest; cannot safely delete remote messages') from exc
    prefix = RANGE_MANIFEST_PREFIX if remote_id.startswith(RANGE_MANIFEST_PREFIX) else MANIFEST_PREFIX
    if not remote_id.startswith(prefix):
        return [message_id]
    try:
        parts = json.loads(remote_id[len(prefix):])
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
