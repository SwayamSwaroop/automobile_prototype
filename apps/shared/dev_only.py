"""Legacy local-only prototype access check, NOT production authentication."""
from fastapi import HTTPException, Request
from apps.settings.config import settings

def local_only(request: Request) -> None:
    if (settings.environment not in {'development', 'dev'}
            or not request.client
            or request.client.host not in {'127.0.0.1', '::1', 'testclient'}):
        raise HTTPException(403, 'Demo data/admin routes require local development access')
