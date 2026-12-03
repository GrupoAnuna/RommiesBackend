import uuid

from django.conf import settings
from django.core.files.storage import storages
from django.core.signals import setting_changed
from django.dispatch import receiver
from django.utils.functional import LazyObject, empty


class ProfilePhotoStorage(LazyObject):
    """Storage de las fotos de perfil (S3 en producción, ver STORAGES en settings).

    Se resuelve al usarse, no al importar el modelo, para que los tests puedan
    cambiarlo con override_settings(STORAGES=...).
    """

    def _setup(self):
        self._wrapped = storages[settings.PROFILE_PHOTOS_STORAGE]


profile_photo_storage = ProfilePhotoStorage()


def get_profile_photo_storage():
    # Callable para el ImageField: así la migración no guarda la configuración
    return profile_photo_storage


@receiver(setting_changed)
def _reset_profile_photo_storage(*, setting, **kwargs):
    if setting in ('STORAGES', 'PROFILE_PHOTOS_STORAGE'):
        profile_photo_storage._wrapped = empty


def profile_photo_path(user, filename):
    # Nombre único en cada subida: nunca se sobrescribe un archivo
    extension = filename.rsplit('.', 1)[-1].lower() if '.' in filename else 'jpg'
    return f'profiles/{user.pk}/{uuid.uuid4().hex}.{extension}'
