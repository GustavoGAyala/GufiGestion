import os

class Config:
    SECRET_KEY = 'tu-clave-secreta-super-segura'
    SQLALCHEMY_DATABASE_URI = 'sqlite:///' + os.path.join(os.path.abspath(os.path.dirname(__file__)), 'instance', 'gufigestion.db')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    APP_NAME = 'GufiGestion'
    LOGO = "logo_gufi.png"
    print(f"Ruta de la base de datos: {SQLALCHEMY_DATABASE_URI}")