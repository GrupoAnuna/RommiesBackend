from functools import lru_cache

from cryptography.fernet import InvalidToken, MultiFernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.signals import setting_changed
from django.db import models
from django.dispatch import receiver

from config.encryption import build_fernet


@lru_cache(maxsize=1)
def get_fernet() -> MultiFernet:
    # La primera clave cifra; las demás solo descifran (rotación de claves)
    return build_fernet(settings.FIELD_ENCRYPTION_KEY)


@receiver(setting_changed)
def _reset_fernet(*, setting, **kwargs):
    if setting == 'FIELD_ENCRYPTION_KEY':
        get_fernet.cache_clear()


class EncryptedTextField(models.TextField):
    """Texto cifrado con Fernet en la base de datos.

    Se cifra al guardar y se descifra al leer; en Python siempre es texto plano.
    Vacío se guarda vacío. No admite búsquedas ni ordenar por su contenido.
    """

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value is None or value == '':
            return value
        return get_fernet().encrypt(value.encode('utf-8')).decode('ascii')

    def from_db_value(self, value, expression, connection):
        if value is None or value == '':
            return value
        try:
            return get_fernet().decrypt(value.encode('ascii')).decode('utf-8')
        except InvalidToken as error:
            raise ImproperlyConfigured(
                'Cannot decrypt an encrypted field: check FIELD_ENCRYPTION_KEY.'
            ) from error
