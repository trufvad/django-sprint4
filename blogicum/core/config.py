import os
from secrets import token_urlsafe


def local_secret_key(base_dir):
    """Keep local sessions valid across restarts without committing a key."""
    configured = os.environ.get('DJANGO_SECRET_KEY')
    if configured:
        return configured
    path = base_dir / '.django-secret-key'
    try:
        return path.read_text(encoding='utf-8').strip()
    except FileNotFoundError:
        secret = token_urlsafe(50)
        try:
            with path.open('x', encoding='utf-8') as stream:
                stream.write(secret)
        except FileExistsError:
            return path.read_text(encoding='utf-8').strip()
        return secret
