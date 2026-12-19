import os


def _boolean_env(name, default):
    value = os.environ.get(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in ("1", "true", "yes", "on"):
        return True
    if normalized in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} debe ser true o false.")


class Config:
    SECRET_KEY = "tu-clave-secreta-super-segura"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    APP_NAME = "GufiGestion"
    LOGO = "Logo_gufi.png"
    PLAN_CLIENTE = os.environ.get("GUFI_PLAN", "pro").lower()
    DEMO_DATA_ENABLED = _boolean_env("GUFI_DEMO_DATA", True)
    QR_PUBLIC_BASE_URL = os.environ.get(
        "GUFI_PUBLIC_URL", "http://192.168.100.2:5000"
    ).strip()
