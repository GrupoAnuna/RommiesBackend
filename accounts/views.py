from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import generics, status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import PHOTO_FORMATS, MeSerializer, PhotoUploadSerializer
from .services import delete_account, delete_file_quietly


@extend_schema(tags=['Me'])
@extend_schema_view(
    get=extend_schema(
        summary='Mi perfil y mis hogares',
        description=(
            '`households` vacío significa que el usuario aún no pertenece a ningún hogar. '
            '`photo_url` es una URL firmada que caduca en 1 h (o null).'
        ),
    ),
    put=extend_schema(summary='Reemplazar mi perfil'),
    patch=extend_schema(
        summary='Editar mi perfil',
        description=(
            'Nombre, apellido, idioma, alergias y contacto de emergencia. '
            'Los datos de salud se guardan cifrados y solo los ven los miembros de tus hogares.'
        ),
    ),
    delete=extend_schema(
        summary='Eliminar mi cuenta',
        description=(
            'No se puede con saldo pendiente en algún hogar (ver /balances/). '
            'Si eras el único miembro de un hogar, el hogar se borra; si eras owner, la propiedad '
            'pasa al admin más antiguo o, si no hay, al miembro más antiguo. '
            'La cuenta de Firebase la borra la app.'
        ),
        responses={204: None},
    ),
)
class MeView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = MeSerializer

    def get_object(self):
        return self.request.user

    def perform_destroy(self, instance):
        delete_account(instance)


@extend_schema(tags=['Me'])
class MePhotoView(APIView):
    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(
        summary='Subir foto de perfil',
        description='Multipart con el campo `photo`: JPEG, PNG o WEBP de hasta 5 MB. Reemplaza la anterior.',
        request={'multipart/form-data': PhotoUploadSerializer},
        responses=MeSerializer,
    )
    def post(self, request):
        serializer = PhotoUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        photo = serializer.validated_data['photo']

        user = request.user
        old_name = user.photo.name
        extension = PHOTO_FORMATS[photo.image.format]
        user.photo.save(f'photo.{extension}', photo, save=False)
        user.save(update_fields=['photo'])
        if old_name:
            delete_file_quietly(user.photo.storage, old_name)
        return Response(MeSerializer(user, context={'request': request}).data)

    @extend_schema(summary='Quitar foto de perfil', request=None, responses=MeSerializer)
    def delete(self, request):
        user = request.user
        if user.photo:
            old_name = user.photo.name
            storage = user.photo.storage
            user.photo = ''
            user.save(update_fields=['photo'])
            delete_file_quietly(storage, old_name)
        return Response(MeSerializer(user, context={'request': request}).data)
