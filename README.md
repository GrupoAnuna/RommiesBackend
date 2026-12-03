# Roomies Backend

API REST de la app Roomies (Flat-Flow API), construida con Django 5.2 y Django REST Framework.
La autenticación se hace exclusivamente con **Firebase Authentication**.

## Requisitos

- Python 3.13
- Una cuenta de servicio de Firebase (archivo JSON)

## Instalación

```bash
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # Linux / macOS

pip install -r requirements.txt
```

1. Copia `.env.example` como `.env` y rellena los valores. Para generar `DJANGO_SECRET_KEY`:

   ```bash
   python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"
   ```

2. Descarga la cuenta de servicio desde la consola de Firebase
   (*Configuración del proyecto → Cuentas de servicio → Generar nueva clave privada*)
   y guárdala como `service-account.json` en la raíz del proyecto, o indica otra ruta en `FIREBASE_CREDENTIALS`.

3. Aplica las migraciones y arranca el servidor:

   ```bash
   python manage.py migrate
   python manage.py runserver
   ```

## Variables de entorno

| Variable | Descripción | Por defecto |
|---|---|---|
| `DJANGO_SECRET_KEY` | Clave secreta de Django (obligatoria) | — |
| `DJANGO_DEBUG` | Modo depuración | `False` |
| `DJANGO_ALLOWED_HOSTS` | Hosts permitidos, separados por comas | `localhost,127.0.0.1` |
| `CORS_ALLOW_ALL_ORIGINS` | Permitir cualquier origen (solo dev) | igual que `DJANGO_DEBUG` |
| `CORS_ALLOWED_ORIGINS` | Orígenes permitidos en prod, separados por comas | vacío |
| `FIREBASE_CREDENTIALS` | Ruta al JSON de la cuenta de servicio | `service-account.json` |
| `FIREBASE_PROJECT_ID` | Proyecto de Firebase si no hay JSON (Cloud Run) | el del entorno |
| `DATABASE_URL` | Base de datos (Cloud SQL en prod) | SQLite local |
| `GS_BUCKET_NAME` | Bucket de Cloud Storage para las fotos de tickets | disco local (`media/`) |
| `FIELD_ENCRYPTION_KEY` | Clave Fernet que cifra los datos de salud del perfil (obligatoria en prod). Varias separadas por comas para rotarla: la primera cifra, todas descifran | derivada de `DJANGO_SECRET_KEY` con `DJANGO_DEBUG=True` o en tests |
| `AWS_STORAGE_BUCKET_NAME` | Bucket de Amazon S3 para las fotos de perfil | el storage por defecto |
| `AWS_S3_REGION_NAME` | Región del bucket de S3, p. ej. `us-east-1` | la de boto3 |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | Credenciales de IAM con `s3:PutObject`, `s3:GetObject` y `s3:DeleteObject` en el bucket | cadena de credenciales de boto3 |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Orígenes https para el admin, separados por comas | vacío |

Para generar `FIELD_ENCRYPTION_KEY`:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Guárdala en Secret Manager: si se pierde, las alergias y los contactos de emergencia guardados
no se pueden descifrar. Para cambiarla, pon la nueva delante de la anterior (`nueva,anterior`).

## Autenticación

El cliente inicia sesión con Firebase y envía el **ID token** en cada petición:

```
Authorization: Bearer <firebase-id-token>
```

En la primera petición el backend verifica el token y crea el usuario (`accounts.User`, con id UUID,
`email` y `firebase_uid`). Los usuarios de la app no tienen contraseña local: la gestiona Firebase.
Todas las rutas requieren autenticación salvo `/health` y la documentación.

Para entrar al admin de Django (`/admin/`) crea una cuenta con contraseña local:

```bash
python manage.py createsuperuser
```

## Endpoints

| Ruta | Descripción |
|---|---|
| `GET /health` | Estado del servicio (público) |
| `/api/docs/` | Swagger UI |
| `/api/schema/` | Esquema OpenAPI |
| `GET/PATCH /api/v1/me/` | Mi perfil y mis hogares (`households: []` = sin hogar) |
| `DELETE /api/v1/me/` | Eliminar mi cuenta (no con saldo pendiente) |
| `POST/DELETE /api/v1/me/photo/` | Subir (multipart, campo `photo`) o quitar la foto de perfil |
| `GET/POST /api/v1/households/` | Mis hogares / crear hogar (el creador es `owner`) |
| `GET/PATCH/DELETE /api/v1/households/<id>/` | Ver (miembro) / editar (admin) / borrar (owner) |
| `POST /api/v1/households/join/` | Unirse con `{"join_code": "..."}` |
| `POST /api/v1/households/<id>/leave/` | Salir del hogar |
| `POST /api/v1/households/<id>/regenerate-code/` | Nuevo código de invitación (admin) |
| `GET /api/v1/households/<id>/members/` | Listar miembros |
| `PATCH/DELETE /api/v1/households/<id>/members/<user_id>/` | Cambiar rol (owner) / expulsar (admin) |
| `/api/v1/tasks/` | Listar / crear tareas |
| `/api/v1/tasks/<id>/` | Ver / editar / borrar una tarea |

## Hogares y roles

Cada usuario puede pertenecer a varios hogares con uno de estos roles:

| Acción | member | admin | owner |
|---|:-:|:-:|:-:|
| Ver hogar y miembros, salir | ✅ | ✅ | ✅ |
| Editar nombre, regenerar código, expulsar a `member` | | ✅ | ✅ |
| Cambiar roles, expulsar a `admin`, borrar hogar | | | ✅ |

- Para transferir la propiedad, el owner asigna `role: "owner"` a otro miembro y pasa a ser `admin`.
- El owner no puede salir mientras haya otros miembros; si es el único, salir borra el hogar.
- Los no miembros reciben 404, así no se revela que el hogar existe.
- Una membresía `invited` aún no da acceso; al unirse con el código pasa a `active`.
- `households.owner` se mantiene sincronizado con la membresía de rol `owner`.

Para otras apps, `households.permissions` ofrece `IsHouseholdMember`, `IsHouseholdAdmin` e
`IsHouseholdOwner`, que funcionan con un `Household` o con cualquier objeto que tenga FK `household`.

## Perfil

- `photo_url` es una URL firmada de S3 que caduca en 1 h; la app la vuelve a pedir con `/me/`.
  Las fotos se guardan privadas en `profiles/<user_id>/<uuid>.<ext>` y la anterior se borra al
  reemplazarla. En local, sin bucket, se guardan en `media/` y se sirven con `DJANGO_DEBUG=True`.
- `allergies`, `emergency_contact_name` y `emergency_contact_phone` se guardan cifrados (Fernet)
  y solo los ven el propio usuario y los miembros activos de sus hogares (`/households/<id>/members/`).
- Eliminar la cuenta: si eras el único miembro de un hogar, se borra; si eras owner, la propiedad pasa
  al admin activo más antiguo o, si no hay, al miembro más antiguo. Si sigues apareciendo en gastos o
  reembolsos de un hogar que continúa, el usuario se anonimiza en vez de borrarse para no alterar los
  saldos de los demás.

## Despliegue en Cloud Run

La imagen se construye con el `Dockerfile` (gunicorn + WhiteNoise para los estáticos del admin).

1. **Cloud SQL**: crea una instancia PostgreSQL en la misma región que el servicio, una base y un usuario.
2. **Bucket** de Cloud Storage para los tickets. La cuenta de servicio de Cloud Run necesita
   *Storage Object Admin* en el bucket y *Cloud SQL Client* en el proyecto.
3. **Secretos** en Secret Manager: `DJANGO_SECRET_KEY`, `DATABASE_URL` (contiene la contraseña),
   `FIELD_ENCRYPTION_KEY` y `AWS_SECRET_ACCESS_KEY`.
4. **Servicio**: conecta la instancia de Cloud SQL (pestaña *Conexiones*) y define las variables:
   `DJANGO_DEBUG=False`, `DJANGO_ALLOWED_HOSTS=<host>.run.app`,
   `DJANGO_CSRF_TRUSTED_ORIGINS=https://<host>.run.app`, `GS_BUCKET_NAME`, `FIREBASE_PROJECT_ID`,
   `AWS_STORAGE_BUCKET_NAME`, `AWS_S3_REGION_NAME` y `AWS_ACCESS_KEY_ID`.
   Firebase usa la cuenta de servicio del servicio, no hace falta subir el JSON.
5. **Migraciones**: un Cloud Run Job con la misma imagen y comando `python manage.py migrate`
   (y `python manage.py createsuperuser --noinput` con `DJANGO_SUPERUSER_*` para el admin).
   Ejecútalo después de cada despliegue que traiga migraciones.

`DATABASE_URL` para Cloud SQL por socket (los `/` y `:` del host van codificados):

```
postgres://USUARIO:CLAVE@%2Fcloudsql%2FPROYECTO%3AREGION%3AINSTANCIA/BASE
```

## Tests

```bash
python manage.py test
```

## Estructura

```
config/          Configuración del proyecto (settings, urls)
accounts/        Usuario (UUID + Firebase), perfil /me/, foto en S3 y datos de salud cifrados
authentication/  Autenticación con Firebase para DRF
households/      Hogares, miembros, roles y permisos
tasks/           Tareas del hogar
analytics/ events/ expenses/ files/ profiles/   (pendientes)
```
