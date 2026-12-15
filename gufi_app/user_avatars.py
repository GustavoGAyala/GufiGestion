import os
import uuid

from flask import current_app


MAX_USER_AVATAR_BYTES = 5 * 1024 * 1024
ALLOWED_USER_AVATAR_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
PREDEFINED_AVATARS = (
    "avatars/avatar_persona.svg",
    "avatars/avatar_pelo_largo.svg",
    "avatars/avatar_unisex.svg",
    "avatars/avatar_dorado.svg",
)
WAREHOUSE_AVATARS = PREDEFINED_AVATARS[:3]
USER_AVATARS = WAREHOUSE_AVATARS + tuple(
    f"avatars/avatar{number}.jpg" for number in range(1, 6)
)
AVATAR_LABELS = {
    "avatars/avatar_persona.svg": "Silueta clásica",
    "avatars/avatar_pelo_largo.svg": "Pelo largo",
    "avatars/avatar_unisex.svg": "Unisex",
    "avatars/avatar_dorado.svg": "Cliente especial",
    **{f"avatars/avatar{number}.jpg": f"Avatar {number}" for number in range(1, 6)},
}
DEFAULT_USER_AVATAR = "avatars/avatar_unisex.svg"


class UserAvatarError(ValueError):
    pass


def save_user_avatar(upload):
    if upload is None or not upload.filename:
        return None

    extension = os.path.splitext(upload.filename)[1].lower()
    if extension not in ALLOWED_USER_AVATAR_EXTENSIONS:
        raise UserAvatarError("Elegí una imagen JPG, PNG o WEBP.")

    content = upload.stream.read(MAX_USER_AVATAR_BYTES + 1)
    if len(content) > MAX_USER_AVATAR_BYTES:
        raise UserAvatarError("La imagen no puede superar los 5 MB.")

    filename = f"{uuid.uuid4().hex}{extension}"
    relative_path = f"uploads/avatars/{filename}"
    upload_folder = current_app.config.get("USER_AVATAR_UPLOAD_FOLDER")
    if not upload_folder:
        upload_folder = os.path.join(current_app.static_folder, "uploads", "avatars")
    saved_path = os.path.join(upload_folder, filename)

    try:
        os.makedirs(upload_folder, exist_ok=True)
        with open(saved_path, "xb") as image_file:
            image_file.write(content)
    except OSError as error:
        try:
            os.remove(saved_path)
        except FileNotFoundError:
            pass
        raise UserAvatarError("No se pudo guardar la imagen seleccionada.") from error

    return relative_path, saved_path


def remove_user_avatar(saved_path):
    if saved_path and os.path.exists(saved_path):
        os.remove(saved_path)
