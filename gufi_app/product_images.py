import os
import uuid

from flask import current_app


MAX_PRODUCT_IMAGE_BYTES = 5 * 1024 * 1024
ALLOWED_PRODUCT_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


class ProductImageError(ValueError):
    pass


def save_product_image(upload):
    if upload is None or not upload.filename:
        return None

    extension = os.path.splitext(upload.filename)[1].lower()
    if extension not in ALLOWED_PRODUCT_IMAGE_EXTENSIONS:
        raise ProductImageError("Elegí una imagen JPG, PNG o WEBP.")

    content = upload.stream.read(MAX_PRODUCT_IMAGE_BYTES + 1)
    if len(content) > MAX_PRODUCT_IMAGE_BYTES:
        raise ProductImageError("La imagen no puede superar los 5 MB.")

    filename = f"{uuid.uuid4().hex}{extension}"
    relative_path = f"uploads/products/{filename}"
    upload_folder = current_app.config.get("PRODUCT_UPLOAD_FOLDER")
    if not upload_folder:
        upload_folder = os.path.join(current_app.static_folder, "uploads", "products")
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
        raise ProductImageError("No se pudo guardar la imagen seleccionada.") from error

    return relative_path, saved_path


def remove_product_image(saved_path):
    if saved_path and os.path.exists(saved_path):
        os.remove(saved_path)
