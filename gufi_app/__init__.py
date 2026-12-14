import os
from decimal import Decimal, ROUND_HALF_UP

from flask import Flask
from flask_login import LoginManager
from sqlalchemy import inspect

from .models import db, Usuario


login_manager = LoginManager()

DB_FOLDER = os.path.join(os.path.dirname(__file__), "..", "instance", "clientes")


def formatear_pesos_argentinos(valor):
    monto = Decimal(str(valor)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    signo = "-" if monto < 0 else ""
    parte_entera, centavos = f"{abs(monto):.2f}".split(".")
    entero_formateado = f"{int(parte_entera):,}".replace(",", ".")
    return f"{signo}$ {entero_formateado},{centavos}"


def normalizar_plan(plan):
    valor = (plan or "").strip().lower()
    if valor in ("core", "basico"):
        return "core"
    if valor in ("inventario", "pro"):
        return "inventario"
    raise ValueError("El plan debe ser 'core' o 'inventario'.")


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(Usuario, int(user_id))


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object("config.Config")

    if test_config:
        app.config.update(test_config)

    if not app.config.get("SQLALCHEMY_DATABASE_URI"):
        app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(
            app.instance_path, "gufigestion.db"
        )
    app.config.setdefault("SQLALCHEMY_TRACK_MODIFICATIONS", False)
    app.config.setdefault("SQLALCHEMY_ENGINE_OPTIONS", {"pool_pre_ping": True})
    app.config.setdefault("PLAN_CLIENTE", "pro")
    app.config.setdefault("MAX_CONTENT_LENGTH", 6 * 1024 * 1024)
    app.config["PLAN_CLIENTE"] = normalizar_plan(app.config["PLAN_CLIENTE"])
    app.jinja_env.filters["ars"] = formatear_pesos_argentinos

    db.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "core.login"
    login_manager.login_message = "Tenés que iniciar sesión para entrar."

    os.makedirs(DB_FOLDER, exist_ok=True)

    # --- Registrar Blueprints ---
    from .core.routes import core_bp

    app.register_blueprint(core_bp)

    from .inventario.routes import inventario_bp

    app.register_blueprint(inventario_bp, url_prefix="/inventario")

    with app.app_context():
        db.create_all()
        usuario_columns = {
            column["name"] for column in inspect(db.engine).get_columns("usuario")
        }
        if "plan" not in usuario_columns:
            plan_anterior = app.config["PLAN_CLIENTE"]
            with db.engine.begin() as connection:
                connection.exec_driver_sql(
                    "ALTER TABLE usuario ADD COLUMN plan "
                    f"VARCHAR(20) NOT NULL DEFAULT '{plan_anterior}'"
                )

        if not app.config.get("TESTING"):
            usuarios_default = [
                ("admin", "admin123", "admin", None),
                ("uli", "uli", "admin", None),
                ("administrador", "administrador", "admin", None),
                ("cliente", "cliente", "cliente", None),
                ("cajero", "cajero", "cajero", None),
            ]

            for username, password, rol, tenant_id in usuarios_default:
                if not Usuario.query.filter_by(username=username).first():
                    u = Usuario(
                        username=username,
                        rol=rol,
                        tenant_id=tenant_id,
                        plan=app.config["PLAN_CLIENTE"],
                    )
                    u.set_password(password)
                    db.session.add(u)
            db.session.commit()

            cliente_demo = Usuario.query.filter_by(
                username="cliente", rol="cliente"
            ).first()
            cajero_demo = Usuario.query.filter_by(
                username="cajero", rol="cajero"
            ).first()
            if (
                cliente_demo is not None
                and cajero_demo is not None
                and cajero_demo.tenant_id is None
            ):
                cajero_demo.tenant_id = cliente_demo.id
                db.session.commit()

            if app.config["DEMO_DATA_ENABLED"]:
                if cliente_demo is not None:
                    from .demo_data import cargar_datos_demo_cliente

                    cargar_datos_demo_cliente(cliente_demo.id)

            try:
                from backup_automatico import iniciar_backup_automatico

                iniciar_backup_automatico()
            except Exception as e:
                print(f"[BACKUP] No se pudo iniciar el backup automático: {e}")

    return app
