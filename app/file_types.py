"""Conservative preview formats, independent of user-supplied Content-Type headers."""
import mimetypes
from pathlib import PurePath

TEXT_PREVIEW_BYTES = 256 * 1024
OFFICE_TYPES = {'.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation'}

IMAGE_TYPES = {
    '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
    '.gif': 'image/gif', '.webp': 'image/webp', '.avif': 'image/avif', '.bmp': 'image/bmp',
    '.ico': 'image/x-icon',
}
AUDIO_TYPES = {'.mp3': 'audio/mpeg', '.wav': 'audio/wav', '.ogg': 'audio/ogg',
               '.m4a': 'audio/mp4', '.aac': 'audio/aac', '.flac': 'audio/flac', '.opus': 'audio/ogg'}
VIDEO_TYPES = {'.mp4': 'video/mp4', '.webm': 'video/webm', '.ogv': 'video/ogg', '.mov': 'video/quicktime'}
TEXT_EXTENSIONS = {'.txt', '.md', '.csv', '.log', '.json', '.xml', '.yaml', '.yml', '.toml',
                   '.ini', '.conf', '.py', '.js', '.ts', '.jsx', '.tsx', '.css', '.html', '.htm',
                   '.svg', '.sh', '.sql', '.env', '.rst'}


def preview_info(filename):
    extension = PurePath(filename).suffix.lower()
    for kind, types in [('image', IMAGE_TYPES), ('audio', AUDIO_TYPES), ('video', VIDEO_TYPES)]:
        if extension in types:
            return {'kind': kind, 'media_type': types[extension]}
    if extension == '.pdf':
        return {'kind': 'pdf', 'media_type': 'application/pdf'}
    if extension in OFFICE_TYPES:
        return {'kind': 'office', 'media_type': OFFICE_TYPES[extension]}
    if extension in TEXT_EXTENSIONS or filename.lower() in {'.env', '.gitignore', 'dockerfile', 'makefile'}:
        return {'kind': 'text', 'media_type': 'text/plain'}
    return {'kind': None, 'media_type': 'application/octet-stream'}


def file_media_type(filename):
    info = preview_info(filename)
    if info['kind'] and info['kind'] != 'text':
        return info['media_type']
    return mimetypes.guess_type(filename)[0] or 'application/octet-stream'
