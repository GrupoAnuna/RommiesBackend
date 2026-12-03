"""Clave de cifrado de los campos sensibles (datos de salud del perfil).

FIELD_ENCRYPTION_KEY es una clave Fernet o varias separadas por comas: la primera
cifra y todas descifran, así se puede rotar la clave sin perder lo ya guardado.
"""
import base64
import hashlib

from cryptography.fernet import Fernet, MultiFernet
from django.core.exceptions import ImproperlyConfigured


def derive_key(secret):
    # Solo para desarrollo y tests: clave estable a partir de SECRET_KEY
    digest = hashlib.sha256(f'field-encryption:{secret}'.encode('utf-8')).digest()
    return base64.urlsafe_b64encode(digest).decode('ascii')


def build_fernet(keys):
    items = [key.strip() for key in keys.split(',') if key.strip()]
    if not items:
        raise ImproperlyConfigured('FIELD_ENCRYPTION_KEY is empty.')
    try:
        return MultiFernet([Fernet(key) for key in items])
    except (ValueError, TypeError) as error:
        raise ImproperlyConfigured(
            'FIELD_ENCRYPTION_KEY must be a Fernet key (32 url-safe base64-encoded bytes). '
            'Generate one with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
        ) from error
