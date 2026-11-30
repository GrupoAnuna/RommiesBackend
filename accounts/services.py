import logging

from django.db import transaction
from django.db.models import Case, IntegerField, ProtectedError, Value, When
from rest_framework.exceptions import ValidationError

from expenses.balances import user_balance
from households.models import Membership
from households.views import BALANCE_PENDING

logger = logging.getLogger(__name__)

DELETED_USER_NAME = 'Usuario eliminado'


def delete_file_quietly(storage, name):
    # Un archivo huérfano en el bucket no debe romper la petición
    if not name:
        return
    try:
        storage.delete(name)
    except Exception:  # noqa: BLE001
        logger.exception('Could not delete file %s', name)


def next_owner(household, leaving):
    """Admin activo más antiguo o, si no hay, el miembro activo más antiguo."""
    return (
        household.memberships.active()
        .exclude(pk=leaving.pk)
        .annotate(admin_first=Case(
            When(role=Membership.ROLE_ADMIN, then=Value(0)),
            default=Value(1),
            output_field=IntegerField(),
        ))
        .order_by('admin_first', 'created_at')
        .first()
    )


@transaction.atomic
def delete_account(user):
    """Saca al usuario de sus hogares y borra la cuenta y su foto.

    Con saldo distinto de 0 en algún hogar no se borra nada (ValidationError).
    """
    memberships = list(user.memberships.active().select_related('household').select_for_update())
    for membership in memberships:
        if user_balance(membership.household, user) != 0:
            raise ValidationError({'detail': BALANCE_PENDING})

    for membership in memberships:
        household = membership.household
        if not household.memberships.active().exclude(pk=membership.pk).exists():
            # Era el único miembro activo: el hogar se va con él
            household.delete()
            continue
        if membership.is_owner:
            household.transfer_ownership(membership, next_owner(household, membership))
        membership.delete()

    # Invitaciones pendientes
    user.memberships.all().delete()

    photo_name = user.photo.name
    storage = user.photo.storage
    try:
        with transaction.atomic():
            user.delete()
    except ProtectedError:
        # Sigue apareciendo en gastos o reembolsos de hogares que continúan: se anonimiza
        # para no descuadrar los saldos de los demás
        anonymize(user)

    if photo_name:
        transaction.on_commit(lambda: delete_file_quietly(storage, photo_name))


def anonymize(user):
    user.email = f'deleted-{user.pk}@deleted.invalid'
    user.firebase_uid = None
    user.name = DELETED_USER_NAME
    user.last_name = ''
    user.photo = ''
    user.allergies = ''
    user.emergency_contact_name = ''
    user.emergency_contact_phone = ''
    user.is_active = False
    user.set_unusable_password()
    user.save()
