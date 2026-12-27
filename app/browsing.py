"""Virtual directories derived from object keys, without remote folder operations."""
from app.api.objects import make_key
from app.models import StoredObject


def normalize_prefix(prefix):
    make_key(prefix, '_')
    return prefix.strip('/') + '/' if prefix.strip('/') else ''


async def browse_bucket(bucket, user, prefix='', q='', page=1, page_size=25):
    prefix = normalize_prefix(prefix)
    query = StoredObject.filter(owner_id=user.id, bucket_id=bucket.id, key__startswith=prefix)
    if q:
        query = query.filter(key__icontains=q)
    rows = await query.order_by('key', 'id').values('id', 'key', 'size')
    folders, direct = {}, []
    for row in rows:
        relative = row['key'][len(prefix):]
        if '/' in relative and not q:
            name = relative.split('/', 1)[0]
            folder = folders.setdefault(name, {'name': name, 'prefix': prefix + name + '/', 'size': 0, 'files': 0})
            folder['size'] += row['size']
            folder['files'] += 1
        else:
            direct.append(row['id'])
    entries = [('folder', folders[name]) for name in sorted(folders)] + [('file', object_id) for object_id in direct]
    selected = entries[(page - 1) * page_size:page * page_size]
    selected_ids = [value for kind, value in selected if kind == 'file']
    file_map = {obj.id: obj for obj in await StoredObject.filter(owner_id=user.id, bucket_id=bucket.id, id__in=selected_ids)} if selected_ids else {}
    result = []
    for kind, value in selected:
        if kind == 'folder':
            result.append({'kind': kind, 'folder': value})
        elif value in file_map:
            result.append({'kind': kind, 'file': file_map[value]})
    parts = prefix.strip('/').split('/') if prefix else []
    crumbs = [{'name': part, 'prefix': '/'.join(parts[:index + 1]) + '/'} for index, part in enumerate(parts)]
    return dict(entries=result, prefix=prefix, crumbs=crumbs, page=page, q=q,
                total_entries=len(entries), parent_prefix='/'.join(parts[:-1]) + '/' if len(parts) > 1 else '',
                total_files=len(rows), total_size=sum(row['size'] for row in rows))
