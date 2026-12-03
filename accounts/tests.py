import io
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import TextField
from django.db.models.functions import Cast
from django.test import override_settings
from PIL import Image
from rest_framework import status
from rest_framework.test import APITestCase

from expenses.models import Expense, ExpenseParticipant, ExpensePayer, Payment
from households.models import Household, Membership
from households.views import BALANCE_PENDING

from .models import User
from .serializers import PHOTO_MAX_BYTES
from .storage import profile_photo_storage

ME_URL = '/api/v1/me/'
PHOTO_URL = '/api/v1/me/photo/'
VERIFY_TOKEN = 'authentication.firebase_auth.firebase_auth.verify_id_token'

# Fotos en memoria: sin disco ni red
IN_MEMORY_STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
    'staticfiles': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
    'profile_photos': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
}


class MeTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(email='ana@example.com', firebase_uid='uid-ana', name='Ana')
        self.client.force_authenticate(user=self.user)

    def test_requires_authentication(self):
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get(ME_URL).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_new_user_has_no_households(self):
        response = self.client.get(ME_URL)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['email'], 'ana@example.com')
        self.assertEqual(response.data['households'], [])

    def test_lists_active_households_only(self):
        home = Household.objects.create(name='Piso Centro', owner=self.user)
        Membership.objects.create(household=home, user=self.user, role=Membership.ROLE_OWNER)
        other_owner = User.objects.create_user(email='otro@example.com', firebase_uid='uid-otro')
        pending = Household.objects.create(name='Pendiente', owner=other_owner)
        Membership.objects.create(household=pending, user=self.user, status=Membership.STATUS_INVITED)

        response = self.client.get(ME_URL)
        self.assertEqual(
            response.data['households'],
            [{'id': str(home.pk), 'name': 'Piso Centro', 'role': 'owner'}],
        )

    def test_update_name_and_locale(self):
        response = self.client.patch(ME_URL, {'name': 'Ana María', 'locale': 'en-US', 'email': 'x@x.com'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertEqual((self.user.name, self.user.locale), ('Ana María', 'en-US'))
        self.assertEqual(self.user.email, 'ana@example.com')


@patch(VERIFY_TOKEN)
class FirebaseAuthenticationTests(APITestCase):
    def get_me(self):
        return self.client.get(ME_URL, HTTP_AUTHORIZATION='Bearer token')

    def test_first_request_creates_user(self, verify):
        verify.return_value = {'uid': 'uid-new', 'email': 'New@Example.com', 'name': 'Nuevo'}

        response = self.get_me()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        user = User.objects.get(firebase_uid='uid-new')
        self.assertEqual((user.email, user.name), ('new@example.com', 'Nuevo'))
        self.assertFalse(user.has_usable_password())
        self.assertEqual(response.data['households'], [])

    def test_existing_user_is_reused(self, verify):
        user = User.objects.create_user(email='ana@example.com', firebase_uid='uid-ana')
        verify.return_value = {'uid': 'uid-ana', 'email': 'ana@example.com'}

        self.get_me()
        self.get_me()

        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(self.get_me().data['id'], str(user.pk))

    def test_recreated_firebase_account_is_relinked_by_verified_email(self, verify):
        user = User.objects.create_user(email='ana@example.com', firebase_uid='uid-old')
        verify.return_value = {'uid': 'uid-new', 'email': 'ana@example.com', 'email_verified': True}

        self.assertEqual(self.get_me().status_code, status.HTTP_200_OK)
        user.refresh_from_db()
        self.assertEqual(user.firebase_uid, 'uid-new')
        self.assertEqual(User.objects.count(), 1)

    def test_unverified_email_cannot_take_over_existing_user(self, verify):
        User.objects.create_user(email='ana@example.com', firebase_uid='uid-old')
        verify.return_value = {'uid': 'uid-new', 'email': 'ana@example.com', 'email_verified': False}

        self.assertEqual(self.get_me().status_code, status.HTTP_401_UNAUTHORIZED)

    def test_token_without_email_is_rejected(self, verify):
        verify.return_value = {'uid': 'uid-phone'}
        self.assertEqual(self.get_me().status_code, status.HTTP_401_UNAUTHORIZED)

    def test_invalid_token(self, verify):
        verify.side_effect = ValueError('bad token')
        self.assertEqual(self.get_me().status_code, status.HTTP_401_UNAUTHORIZED)

    def test_inactive_user_is_rejected(self, verify):
        User.objects.create_user(email='ana@example.com', firebase_uid='uid-ana', is_active=False)
        verify.return_value = {'uid': 'uid-ana', 'email': 'ana@example.com'}
        self.assertEqual(self.get_me().status_code, status.HTTP_401_UNAUTHORIZED)


def make_image(name='foto.jpg', image_format='JPEG', size=(20, 20)):
    buffer = io.BytesIO()
    Image.new('RGB', size, 'orange').save(buffer, image_format)
    return SimpleUploadedFile(name, buffer.getvalue(), content_type=f'image/{image_format.lower()}')


class ProfileTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(email='ana@example.com', firebase_uid='uid-ana', name='Ana')
        self.client.force_authenticate(user=self.user)

    def test_get_returns_profile_fields(self):
        response = self.client.get(ME_URL)

        self.assertEqual(
            set(response.data),
            {'id', 'email', 'name', 'last_name', 'locale', 'created_at', 'photo_url', 'allergies',
             'emergency_contact_name', 'emergency_contact_phone', 'households'},
        )
        self.assertIsNone(response.data['photo_url'])
        self.assertEqual(response.data['allergies'], '')

    def test_update_profile_trims_texts(self):
        response = self.client.patch(ME_URL, {
            'name': '  Ana ',
            'last_name': ' García ',
            'allergies': '  Penicilina, nueces  ',
            'emergency_contact_name': ' Luis ',
            'emergency_contact_phone': ' +52 (55) 1234-5678 ',
        })

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.user.refresh_from_db()
        self.assertEqual(self.user.name, 'Ana')
        self.assertEqual(self.user.last_name, 'García')
        self.assertEqual(self.user.allergies, 'Penicilina, nueces')
        self.assertEqual(self.user.emergency_contact_name, 'Luis')
        self.assertEqual(self.user.emergency_contact_phone, '+52 (55) 1234-5678')
        self.assertEqual(response.data['emergency_contact_phone'], '+52 (55) 1234-5678')

    def test_name_cannot_be_blank(self):
        for name in ['', '   ']:
            response = self.client.patch(ME_URL, {'name': name})
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn('name', response.data)
        self.user.refresh_from_db()
        self.assertEqual(self.user.name, 'Ana')

    def test_phone_validation(self):
        invalid = ['123456', '1234567890123456', '55-12a4-5678', '55+1234567', '++521234567']
        for phone in invalid:
            response = self.client.patch(ME_URL, {'emergency_contact_phone': phone})
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, phone)
            self.assertIn('emergency_contact_phone', response.data)

        for phone in ['1234567', '+123456789012345', '(55) 1234-5678', '']:
            response = self.client.patch(ME_URL, {'emergency_contact_phone': phone})
            self.assertEqual(response.status_code, status.HTTP_200_OK, phone)

    def test_health_data_is_encrypted_in_database(self):
        self.client.patch(ME_URL, {
            'allergies': 'Penicilina',
            'emergency_contact_name': 'Luis Pérez',
            'emergency_contact_phone': '+5215512345678',
        })

        raw = User.objects.filter(pk=self.user.pk).values_list(
            Cast('allergies', TextField()),
            Cast('emergency_contact_name', TextField()),
            Cast('emergency_contact_phone', TextField()),
        ).get()
        for stored, plain in zip(raw, ['Penicilina', 'Luis Pérez', '+5215512345678']):
            self.assertTrue(stored)
            self.assertNotIn(plain, stored)
        # Vacío se guarda vacío
        self.client.patch(ME_URL, {'allergies': ''})
        raw_allergies = User.objects.filter(pk=self.user.pk).values_list(
            Cast('allergies', TextField()), flat=True,
        ).get()
        self.assertEqual(raw_allergies, '')

        user = User.objects.get(pk=self.user.pk)
        self.assertEqual(user.emergency_contact_name, 'Luis Pérez')
        self.assertEqual(self.client.get(ME_URL).data['emergency_contact_phone'], '+5215512345678')


@override_settings(STORAGES=IN_MEMORY_STORAGES)
class PhotoTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(email='ana@example.com', firebase_uid='uid-ana', name='Ana')
        self.client.force_authenticate(user=self.user)

    def upload(self, photo):
        return self.client.post(PHOTO_URL, {'photo': photo}, format='multipart')

    def test_upload_returns_profile_with_absolute_url(self):
        response = self.upload(make_image('selfie.png', 'PNG'))

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.user.refresh_from_db()
        self.assertRegex(self.user.photo.name, rf'^profiles/{self.user.pk}/[0-9a-f]{{32}}\.png$')
        self.assertTrue(profile_photo_storage.exists(self.user.photo.name))
        self.assertTrue(response.data['photo_url'].startswith('http://testserver/'))
        self.assertEqual(response.data['email'], 'ana@example.com')
        self.assertIn('households', response.data)

    def test_extension_follows_real_format(self):
        self.upload(make_image('foto.png', 'WEBP'))
        self.user.refresh_from_db()
        self.assertTrue(self.user.photo.name.endswith('.webp'))

    def test_replacing_deletes_previous_photo(self):
        self.upload(make_image())
        self.user.refresh_from_db()
        first = self.user.photo.name

        self.upload(make_image('otra.jpg'))
        self.user.refresh_from_db()

        self.assertNotEqual(self.user.photo.name, first)
        self.assertFalse(profile_photo_storage.exists(first))
        self.assertTrue(profile_photo_storage.exists(self.user.photo.name))

    def test_rejects_invalid_files(self):
        fake = SimpleUploadedFile('foto.jpg', b'no es una imagen', content_type='image/jpeg')
        for photo in [fake, make_image('foto.gif', 'GIF')]:
            response = self.upload(photo)
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn('photo', response.data)
        response = self.client.post(PHOTO_URL, {}, format='multipart')
        self.assertIn('photo', response.data)
        self.user.refresh_from_db()
        self.assertFalse(self.user.photo)

    def test_rejects_photos_over_5_mb(self):
        self.assertEqual(PHOTO_MAX_BYTES, 5 * 1024 * 1024)
        with patch('accounts.serializers.PHOTO_MAX_BYTES', 100):
            response = self.upload(make_image(size=(200, 200)))
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('photo', response.data)

    def test_delete_photo(self):
        self.upload(make_image())
        self.user.refresh_from_db()
        name = self.user.photo.name

        response = self.client.delete(PHOTO_URL)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsNone(response.data['photo_url'])
        self.user.refresh_from_db()
        self.assertFalse(self.user.photo)
        self.assertFalse(profile_photo_storage.exists(name))
        # Sin foto también responde 200
        self.assertEqual(self.client.delete(PHOTO_URL).status_code, status.HTTP_200_OK)

    def test_requires_authentication(self):
        self.client.force_authenticate(user=None)
        self.assertEqual(self.upload(make_image()).status_code, status.HTTP_401_UNAUTHORIZED)


@override_settings(STORAGES=IN_MEMORY_STORAGES)
class DeleteAccountTests(APITestCase):
    def setUp(self):
        self.ana = User.objects.create_user(email='ana@example.com', firebase_uid='uid-ana', name='Ana')
        self.beto = User.objects.create_user(email='beto@example.com', firebase_uid='uid-beto', name='Beto')
        self.carla = User.objects.create_user(email='carla@example.com', firebase_uid='uid-carla', name='Carla')
        self.client.force_authenticate(user=self.ana)

    def household(self, name, owner, members=()):
        household = Household.objects.create(name=name, owner=owner)
        Membership.objects.create(household=household, user=owner, role=Membership.ROLE_OWNER)
        for user, role in members:
            Membership.objects.create(household=household, user=user, role=role)
        return household

    def expense(self, household, paid_by, shares):
        amount = sum(Decimal(share) for _, share in shares)
        expense = Expense.objects.create(household=household, title='Súper', amount=amount,
                                         spent_on=date(2026, 11, 1))
        ExpensePayer.objects.create(expense=expense, user=paid_by, amount=amount)
        for user, share in shares:
            ExpenseParticipant.objects.create(expense=expense, user=user, amount=Decimal(share))
        return expense

    def test_deletes_user_and_photo(self):
        self.client.post(PHOTO_URL, {'photo': make_image()}, format='multipart')
        self.ana.refresh_from_db()
        photo = self.ana.photo.name

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.delete(ME_URL)

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(User.objects.filter(pk=self.ana.pk).exists())
        self.assertFalse(profile_photo_storage.exists(photo))

    def test_pending_balance_blocks_deletion(self):
        home = self.household('Piso', self.beto, [(self.ana, Membership.ROLE_MEMBER)])
        self.expense(home, paid_by=self.beto, shares=[(self.ana, '20.00')])

        response = self.client.delete(ME_URL)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data['detail'], BALANCE_PENDING)
        self.assertTrue(User.objects.filter(pk=self.ana.pk).exists())
        self.assertTrue(home.get_membership(self.ana))

    def test_sole_member_household_is_deleted(self):
        home = self.household('Solo yo', self.ana)
        # Una invitación pendiente no cuenta como miembro activo
        Membership.objects.create(household=home, user=self.beto, status=Membership.STATUS_INVITED)

        response = self.client.delete(ME_URL)

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Household.objects.filter(pk=home.pk).exists())
        self.assertFalse(User.objects.filter(pk=self.ana.pk).exists())

    def test_ownership_goes_to_oldest_admin(self):
        home = self.household('Piso', self.ana, [
            (self.beto, Membership.ROLE_MEMBER),
            (self.carla, Membership.ROLE_ADMIN),
        ])

        self.assertEqual(self.client.delete(ME_URL).status_code, status.HTTP_204_NO_CONTENT)

        home.refresh_from_db()
        self.assertEqual(home.owner, self.carla)
        self.assertEqual(home.get_membership(self.carla).role, Membership.ROLE_OWNER)
        self.assertEqual(home.get_membership(self.beto).role, Membership.ROLE_MEMBER)
        self.assertEqual(home.memberships.count(), 2)

    def test_ownership_goes_to_oldest_member_without_admins(self):
        home = self.household('Piso', self.ana, [
            (self.beto, Membership.ROLE_MEMBER),
            (self.carla, Membership.ROLE_MEMBER),
        ])

        self.assertEqual(self.client.delete(ME_URL).status_code, status.HTTP_204_NO_CONTENT)

        home.refresh_from_db()
        self.assertEqual(home.owner, self.beto)
        self.assertEqual(home.get_membership(self.beto).role, Membership.ROLE_OWNER)

    def test_member_leaves_household(self):
        home = self.household('Piso', self.beto, [(self.ana, Membership.ROLE_ADMIN)])

        self.assertEqual(self.client.delete(ME_URL).status_code, status.HTTP_204_NO_CONTENT)

        home.refresh_from_db()
        self.assertEqual(home.owner, self.beto)
        self.assertEqual(list(home.memberships.values_list('user', flat=True)), [self.beto.pk])

    def test_settled_history_anonymizes_instead_of_breaking_balances(self):
        home = self.household('Piso', self.beto, [(self.ana, Membership.ROLE_MEMBER)])
        self.expense(home, paid_by=self.beto, shares=[(self.ana, '20.00')])
        Payment.objects.create(household=home, from_user=self.ana, to_user=self.beto, amount=Decimal('20.00'))
        self.client.patch(ME_URL, {'allergies': 'Nueces', 'last_name': 'García'})

        response = self.client.delete(ME_URL)

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        ana = User.objects.get(pk=self.ana.pk)
        self.assertFalse(ana.is_active)
        self.assertIsNone(ana.firebase_uid)
        self.assertNotEqual(ana.email, 'ana@example.com')
        self.assertEqual((ana.last_name, ana.allergies), ('', ''))
        self.assertFalse(home.memberships.filter(user=ana).exists())
        self.assertEqual(Expense.objects.filter(household=home).count(), 1)
        # Se puede volver a registrar con el mismo correo
        User.objects.create_user(email='ana@example.com', firebase_uid='uid-ana-nueva')
