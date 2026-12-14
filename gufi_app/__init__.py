import os
from flask import Flask
from flask_login import LoginManager
from .models import db, Usuario


login_manager = LoginManager()

DB_FOLDER = os.path.join(os.path.dirname(__file__), "..", "instance", "clientes")


@login_manager.user_loader
def load_user(user_id):
    return Usuario.query.get(int(user_id))


def create_app():
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object("config.Config")

    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(
        app.instance_path, "gufigestion.db"
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"pool_pre_ping": True}

    db.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "core.login"
    login_manager.login_message = "Tenés que iniciar sesión para entrar."

    os.makedirs(DB_FOLDER, exist_ok=True)

    # --- Registrar Blueprints ---
    from .core.routes import core_bp

    app.register_blueprint(core_bp)

    # Lógica para determinar el plan del cliente
    plan_del_cliente = "pro"  # O 'basico'

    if plan_del_cliente == "pro":
        from .inventario.routes import inventario_bp

        app.register_blueprint(inventario_bp, url_prefix="/inventario")

    # --- Crear tablas, usuarios por defecto y datos de prueba ---
    with app.app_context():
        db.create_all()

        usuarios_default = [
            ("admin", "admin123", "admin", None),
            ("uli", "uli", "admin", None),
            ("administrador", "administrador", "admin", None),
            ("cliente", "cliente", "cliente", None),
            ("cajero", "cajero", "cajero", None),
        ]

        for username, password, rol, tenant_id in usuarios_default:
            if not Usuario.query.filter_by(username=username).first():
                u = Usuario(username=username, rol=rol, tenant_id=tenant_id)
                u.set_password(password)
                db.session.add(u)
        db.session.commit()

        # Backup automático
        try:
            from backup_automatico import iniciar_backup_automatico

            iniciar_backup_automatico()
        except Exception as e:
            print(f"[BACKUP] No se pudo iniciar el backup automático: {e}")

    return app
