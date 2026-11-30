import re

from rest_framework import serializers

from households.models import Membership

from .models import User

# Foto de perfil: la app la recorta y comprime antes de subirla
PHOTO_MAX_BYTES = 5 * 1024 * 1024
# Formato que detecta Pillow → extensión del archivo guardado
PHOTO_FORMATS = {'JPEG': 'jpg', 'PNG': 'png', 'WEBP': 'webp'}

# «+» opcional al inicio y luego dígitos, espacios, guiones o paréntesis
PHONE_REGEX = re.compile(r'^\+?[\d\s\-()]+$')
PHONE_MIN_DIGITS = 7
PHONE_MAX_DIGITS = 15


def photo_url(user, request=None):
    """URL absoluta de la foto (firmada si está en S3) o None si no tiene."""
    if not user.photo:
        return None
    url = user.photo.url
    return request.build_absolute_uri(url) if request else url


def validate_phone(value):
    if not value:
        return value
    digits = sum(char.isdigit() for char in value)
    if not PHONE_REGEX.match(value) or not PHONE_MIN_DIGITS <= digits <= PHONE_MAX_DIGITS:
        raise serializers.ValidationError(
            'Enter a valid phone number: 7 to 15 digits, optionally starting with +.'
        )
    return value


class MyHouseholdSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source='household.id', read_only=True)
    name = serializers.CharField(source='household.name', read_only=True)

    class Meta:
        model = Membership
        fields = ['id', 'name', 'role']


class MeSerializer(serializers.ModelSerializer):
    photo_url = serializers.SerializerMethodField()
    # Hogares activos del usuario; lista vacía = usuario sin hogar
    households = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id', 'email', 'name', 'last_name', 'locale', 'created_at', 'photo_url',
            'allergies', 'emergency_contact_name', 'emergency_contact_phone', 'households',
        ]
        # Los CharField de DRF ya recortan los espacios de los extremos
        read_only_fields = ['id', 'email', 'created_at']

    def get_photo_url(self, obj) -> str | None:
        return photo_url(obj, self.context.get('request'))

    def get_households(self, obj) -> list[dict]:
        memberships = obj.memberships.active().select_related('household').order_by('created_at')
        return MyHouseholdSerializer(memberships, many=True).data

    def validate_name(self, value):
        if not value.strip():
            raise serializers.ValidationError('Name cannot be empty.')
        return value.strip()

    def validate_emergency_contact_phone(self, value):
        return validate_phone(value)


class PhotoUploadSerializer(serializers.Serializer):
    photo = serializers.ImageField(help_text='JPEG, PNG o WEBP de hasta 5 MB.')

    def validate_photo(self, value):
        if value.size > PHOTO_MAX_BYTES:
            raise serializers.ValidationError('The photo must be 5 MB or smaller.')
        image_format = getattr(getattr(value, 'image', None), 'format', None)
        if image_format not in PHOTO_FORMATS:
            raise serializers.ValidationError('Use a JPEG, PNG or WEBP photo.')
        return value
