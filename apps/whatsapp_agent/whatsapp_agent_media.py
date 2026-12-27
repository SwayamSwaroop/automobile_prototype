"""Private local photo store for body-shop group attachments.
Not served from Motorix's public /media mount. No AI vision or Meta media download here.
"""
import asyncio
from pathlib import Path
from fastapi import Request
from apps.shared.exceptions import AppError, ValidationErrorApp
from .whatsapp_agent_auth import agent_settings

MAX_BYTES=5*1024*1024


def root():
    from apps.settings.config import ROOT_DIR, get_settings
    path=Path(agent_settings().wa_agent_photo_dir).expanduser()
    path=(path if path.is_absolute() else ROOT_DIR/path).resolve()
    public=get_settings().media_root_path.resolve()
    if path==public or path.is_relative_to(public):
        raise AppError('Photo store cannot be inside public media directory',status_code=503)
    return path


def path_for(message_id):
    from uuid import UUID
    return root()/str(UUID(message_id))


async def read_photo(request: Request):
    buf=bytearray()
    async for chunk in request.stream():
        if len(buf)+len(chunk)>MAX_BYTES: raise AppError('Photo exceeds 5 MB',status_code=413)
        buf.extend(chunk)
    content=bytes(buf)
    if content.startswith(b'\xff\xd8\xff'): kind='image/jpeg'
    elif content.startswith(b'\x89PNG\r\n\x1a\n'): kind='image/png'
    elif len(content)>=12 and content[:4]==b'RIFF' and content[8:12]==b'WEBP': kind='image/webp'
    else: raise ValidationErrorApp('Only JPEG, PNG or WebP photos are accepted')
    if request.headers.get('content-type','').split(';')[0].strip().lower()!=kind:
        raise ValidationErrorApp('Photo Content-Type does not match file signature')
    return content,kind


async def write_photo(message_id,content):
    path=path_for(message_id)
    def save():
        path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        # Exclusive creation protects an existing file. DB transaction controls visibility.
        import os
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        try:
            with os.fdopen(fd,'wb') as f: f.write(content)
        except BaseException:
            path.unlink(missing_ok=True);raise
    await asyncio.to_thread(save)
    return path
