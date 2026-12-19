import os
import json
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import wraps
from io import BytesIO
from urllib.parse import parse_qs, urljoin, urlsplit

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    has_app_context,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import (
    current_user,
    login_required,
    login_user,
    logout_user,
)
import qrcode
from qrcode.image.svg import SvgPathImage
from sqlalchemy import create_engine, func, or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import joinedload, sessionmaker
from werkzeug.utils import safe_join

from .. import formatear_pesos_argentinos, normalizar_plan
from ..models import (
    Almacen,
    Caja,
    ConfiguracionCliente,
    Cliente,
    ItemVentaPOS,
    Movimiento,
    PagoVentaPOS,
    Producto,
    ProductoAlmacen,
    ProductoEliminado,
    Puntaje,
    Usuario,
    VentaPOS,
    db,
    ensure_compatibility_columns,
    utcnow_naive,
)
from ..product_images import (
    ProductImageError,
    remove_product_image,
    save_product_image,
)
from ..user_avatars import (
    AVATAR_LABELS,
    DEFAULT_USER_AVATAR,
    PREDEFINED_AVATARS,
    USER_AVATARS,
    UserAvatarError,
    remove_user_avatar,
    save_user_avatar,
)


core_bp = Blueprint("core", __name__)
DB_FOLDER = os.path.join(os.path.dirname(__file__), "..", "..", "instance", "clientes")
CONSUMIDOR_FINAL_CUIT = "CF-DEFAULT"


def get_cliente_db_path(tenant_id):
    return os.path.join(DB_FOLDER, f"cliente_{tenant_id}.db")


def _ensure_database_compatibility(engine):
    default_plan = (
        current_app.config["PLAN_CLIENTE"] if has_app_context() else "inventario"
    )
    ensure_compatibility_columns(engine, default_plan)


@core_bp.app_template_global()
def static_image_url(filename):
    static_folder = current_app.static_folder or ""
    image_path = safe_join(static_folder, filename or "")
    if image_path and os.path.isfile(image_path):
        return url_for("static", filename=filename)
    return url_for("static", filename=current_app.config["LOGO"])


def get_tenant_id():
    if not current_user.is_authenticated:
        return None
    if current_user.rol == "admin":
        return session.get("tenant_activo")
    if current_user.rol == "cliente":
        return current_user.id
    if current_user.rol in ("cajero", "administrador"):
        return current_user.tenant_id
    return None


def get_plan_tenant(tenant_id):
    if tenant_id is None:
        return current_app.config["PLAN_CLIENTE"]
    tenant = db.session.get(Usuario, tenant_id)
    if tenant is None or tenant.rol != "cliente":
        return "core"
    return normalizar_plan(tenant.plan)


def get_plan_actual():
    if not current_user.is_authenticated:
        return current_app.config["PLAN_CLIENTE"]
    if current_user.rol == "admin":
        tenant_id = session.get("tenant_activo")
        if tenant_id is None:
            return current_app.config["PLAN_CLIENTE"]
        return get_plan_tenant(tenant_id)
    return get_plan_tenant(get_tenant_id())


def get_db_session():
    tenant_id = get_tenant_id()
    if tenant_id is None:
        return db.session

    engine = create_engine(f"sqlite:///{get_cliente_db_path(tenant_id)}")
    db.metadata.create_all(engine)
    _ensure_database_compatibility(engine)
    session_factory = sessionmaker(bind=engine)
    return session_factory()


def init_cliente_db(tenant_id):
    engine = create_engine(f"sqlite:///{get_cliente_db_path(tenant_id)}")
    db.metadata.create_all(engine)
    _ensure_database_compatibility(engine)
    engine.dispose()


def _producto_publico(producto_id, tenant_id):
    if tenant_id is None:
        producto = db.session.get(Producto, producto_id)
        return producto if producto and producto.activo else None

    tenant = db.session.get(Usuario, tenant_id)
    if tenant is None or tenant.rol != "cliente" or not tenant.activo:
        return None

    database_path = get_cliente_db_path(tenant_id)
    if not os.path.isfile(database_path):
        return None
    engine = create_engine(f"sqlite:///{database_path}")
    db_sess = sessionmaker(bind=engine)()
    try:
        producto = db_sess.get(Producto, producto_id)
        return producto if producto and producto.activo else None
    finally:
        db_sess.close()
        engine.dispose()


def _tenant_id_de_qr():
    raw_tenant_id = request.args.get("tenant_id") or request.args.get("tenat_id")
    if raw_tenant_id is None:
        return None
    try:
        return int(raw_tenant_id)
    except ValueError:
        abort(404)


def _url_producto_publico_qr(producto_id, tenant_id):
    endpoint = "core.ver_producto_publico"
    values = {"producto_id": producto_id, "tenant_id": tenant_id}
    base_url = current_app.config.get("QR_PUBLIC_BASE_URL", "").strip()
    if not base_url:
        return url_for(endpoint, **values, _external=True)

    parsed_url = urlsplit(base_url)
    if (
        parsed_url.scheme not in ("http", "https")
        or not parsed_url.netloc
        or not parsed_url.hostname
        or parsed_url.username is not None
        or parsed_url.password is not None
        or parsed_url.query
        or parsed_url.fragment
    ):
        raise ValueError(
            "GUFI_PUBLIC_URL debe ser una URL http(s) sin query ni fragmento."
        )

    path = url_for(endpoint, **values)
    return urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))


def rol_requerido(*roles, permiso=None):
    def decorator(view):
        @wraps(view)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated or current_user.rol not in roles:
                flash("No tenés permiso para acceder a esta sección.", "error")
                return redirect(url_for("core.panel"))
            permisos = (permiso,) if isinstance(permiso, str) else permiso or ()
            if current_user.rol == "administrador" and any(
                not getattr(current_user, nombre, False) for nombre in permisos
            ):
                flash("Tu perfil no tiene permiso para realizar esta acción.", "error")
                return redirect(url_for("core.panel"))
            return view(*args, **kwargs)

        return decorated_function

    return decorator


@core_bp.app_context_processor
def inject_config():
    tenant_id = get_tenant_id()
    config_cliente = None
    if tenant_id is not None:
        config_cliente = db.session.get(ConfiguracionCliente, tenant_id)
    configured_color = config_cliente.color_primario if config_cliente else ""
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", configured_color):
        configured_color = "#1e3a8a"
    return {
        "config_cliente": config_cliente,
        "tenant_id": tenant_id,
        "app_plan": get_plan_actual(),
        "app_primary_color": configured_color,
        "app_theme_key": f"gufi-theme-{tenant_id or 'global'}",
    }


@core_bp.route("/")
def inicio():
    if current_user.is_authenticated:
        return redirect(url_for("core.panel"))
    return redirect(url_for("core.login"))


@core_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("core.panel"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        usuario = Usuario.query.filter_by(username=username).first()

        if usuario and usuario.activo and usuario.check_password(password):
            tenant_id = usuario.id if usuario.rol == "cliente" else usuario.tenant_id
            tenant_activo = True
            if usuario.rol in ("cajero", "administrador"):
                tenant = db.session.get(Usuario, tenant_id) if tenant_id else None
                tenant_activo = bool(
                    tenant and tenant.rol == "cliente" and tenant.activo
                )
            if tenant_activo:
                login_user(usuario)
                if tenant_id is not None:
                    init_cliente_db(tenant_id)
                return redirect(url_for("core.panel"))

        flash("Usuario o contraseña incorrectos, o usuario deshabilitado.", "error")

    return render_template("login.html", config=current_app.config)


@core_bp.route("/logout")
@login_required
def logout():
    session.pop("tenant_activo", None)
    session.pop("caja_activa_id", None)
    session.pop("caja_activa_tenant_id", None)
    logout_user()
    return redirect(url_for("core.login"))


@core_bp.route("/panel")
@login_required
def panel():
    resumen_panel = None
    estadisticas_cajeros_panel = []
    plan = get_plan_actual()
    if current_user.rol == "admin":
        datos = _datos_estadisticas_globales_admin()
        resumen_panel = {
            "titulo": "Estadísticas globales",
            "negocios": len(datos["clientes"]),
            "cajeros": len(datos["cajeros"]),
            "ventas": datos["total_ventas"],
            "cantidad_ventas": sum(
                negocio["cantidad_ventas"] for negocio in datos["clientes"]
            ),
            "unidades": datos["total_unidades"],
            "diferencia_abs": datos["total_diferencias"],
            "diferencia_neta": sum(
                cajero["diferencia_neta"] for cajero in datos["cajeros"]
            ),
        }
        estadisticas_cajeros_panel = datos["cajeros"]
    else:
        tenant_id = get_tenant_id()
        if tenant_id is not None:
            db_sess = get_db_session()
            try:
                if plan == "core" and current_user.rol == "cliente":
                    resumen = _resumen_core_tenant(db_sess)
                    resumen_panel = {
                        "titulo": "Estadísticas",
                        "core": True,
                        **resumen,
                    }
                elif plan == "inventario":
                    cajeros = (
                        Usuario.query.filter_by(rol="cajero", tenant_id=tenant_id)
                        .order_by(Usuario.username)
                        .all()
                    )
                    operadores = (
                        [current_user] if current_user.rol == "cajero" else cajeros
                    )
                    metricas = _estadisticas_por_cajero(db_sess, operadores)
                    if current_user.rol in ("cliente", "administrador"):
                        resumen = _resumen_global_tenant(db_sess)
                        titulo = "Estadísticas de tu negocio"
                    else:
                        resumen = (
                            metricas[0]
                            if metricas
                            else {
                                "ventas": 0.0,
                                "cantidad_ventas": 0,
                                "unidades": 0,
                                "diferencia_abs": 0.0,
                                "diferencia_neta": 0.0,
                            }
                        )
                        titulo = "Tus estadísticas"
                    resumen_panel = {
                        "titulo": titulo,
                        "negocios": 1,
                        "cajeros": len(operadores),
                        **resumen,
                    }
                    estadisticas_cajeros_panel = metricas
            finally:
                db_sess.close()

    tenants = []
    if current_user.rol == "admin":
        tenants = Usuario.query.filter_by(rol="cliente", activo=True).all()

    return render_template(
        "panel.html",
        config=current_app.config,
        user=current_user,
        resumen_panel=resumen_panel,
        estadisticas_cajeros_panel=estadisticas_cajeros_panel,
        operaciones_cajeros_panel=sorted(
            [
                {
                    **operacion,
                    "cajero_index": indice,
                    "cajero": cajero["nombre"],
                    "negocio": cajero.get("negocio"),
                }
                for indice, cajero in enumerate(estadisticas_cajeros_panel)
                for operacion in cajero.get("operaciones", [])
            ],
            key=lambda operacion: operacion["timestamp"],
            reverse=True,
        ),
        tenants=tenants,
        tenant_activo=session.get("tenant_activo"),
        plan=plan,
    )


def _operacion_dashboard(venta):
    hora_local = venta.creada_en + timedelta(hours=3)
    return {
        "id": venta.id,
        "total": float(venta.total or 0),
        "timestamp": hora_local.isoformat(timespec="seconds"),
        "fecha": hora_local.strftime("%d/%m/%Y"),
        "hora": hora_local.strftime("%H:%M"),
    }


def _estadisticas_por_cajero(db_sess, operadores):
    operador_ids = [operador.id for operador in operadores]
    estadisticas = [
        {
            "id": operador.id,
            "nombre": operador.username,
            "negocio": None,
            "operaciones": [],
            "ventas": 0.0,
            "cantidad_ventas": 0,
            "unidades": 0,
            "diferencia_abs": 0.0,
            "diferencia_neta": 0.0,
            "cajas_cerradas": 0,
        }
        for operador in operadores
    ]
    por_id = {operador["id"]: operador for operador in estadisticas}
    if not operador_ids:
        return estadisticas

    for cajero_id, ventas, cantidad in (
        db_sess.query(
            VentaPOS.cajero_id,
            func.sum(VentaPOS.total),
            func.count(VentaPOS.id),
        )
        .filter(VentaPOS.cajero_id.in_(operador_ids))
        .group_by(VentaPOS.cajero_id)
    ):
        por_id[cajero_id]["ventas"] = float(ventas or 0)
        por_id[cajero_id]["cantidad_ventas"] = int(cantidad or 0)

    for venta in (
        db_sess.query(VentaPOS)
        .filter(VentaPOS.cajero_id.in_(operador_ids))
        .order_by(VentaPOS.creada_en, VentaPOS.id)
    ):
        por_id[venta.cajero_id]["operaciones"].append(_operacion_dashboard(venta))

    for cajero_id, unidades in (
        db_sess.query(
            VentaPOS.cajero_id,
            func.sum(ItemVentaPOS.cantidad),
        )
        .join(ItemVentaPOS, ItemVentaPOS.venta_id == VentaPOS.id)
        .filter(VentaPOS.cajero_id.in_(operador_ids))
        .group_by(VentaPOS.cajero_id)
    ):
        por_id[cajero_id]["unidades"] = int(unidades or 0)

    for cajero_id, diferencia_abs, diferencia_neta, cierres in (
        db_sess.query(
            Caja.cajero_id,
            func.sum(func.abs(Caja.diferencia)),
            func.sum(Caja.diferencia),
            func.count(Caja.id),
        )
        .filter(
            Caja.cajero_id.in_(operador_ids),
            Caja.cerrada_en.is_not(None),
            Caja.diferencia.is_not(None),
        )
        .group_by(Caja.cajero_id)
    ):
        por_id[cajero_id]["diferencia_abs"] = float(diferencia_abs or 0)
        por_id[cajero_id]["diferencia_neta"] = float(diferencia_neta or 0)
        por_id[cajero_id]["cajas_cerradas"] = int(cierres or 0)
    return estadisticas


def _resumen_global_tenant(db_sess):
    ventas, cantidad = db_sess.query(
        func.coalesce(func.sum(VentaPOS.total), 0.0),
        func.count(VentaPOS.id),
    ).one()
    unidades = db_sess.query(func.coalesce(func.sum(ItemVentaPOS.cantidad), 0)).scalar()
    diferencia_abs, diferencia_neta = (
        db_sess.query(
            func.coalesce(func.sum(func.abs(Caja.diferencia)), 0.0),
            func.coalesce(func.sum(Caja.diferencia), 0.0),
        )
        .filter(
            Caja.cerrada_en.is_not(None),
            Caja.diferencia.is_not(None),
        )
        .one()
    )
    return {
        "ventas": float(ventas or 0),
        "cantidad_ventas": int(cantidad or 0),
        "unidades": int(unidades or 0),
        "diferencia_abs": float(diferencia_abs or 0),
        "diferencia_neta": float(diferencia_neta or 0),
    }


def _resumen_core_tenant(db_sess):
    clientes = db_sess.query(func.count(Cliente.id)).scalar()
    ventas, cantidad_ventas = (
        db_sess.query(
            func.coalesce(func.sum(Movimiento.monto), 0.0),
            func.count(Movimiento.id),
        )
        .filter(Movimiento.tipo == "venta")
        .one()
    )
    devoluciones = (
        db_sess.query(func.coalesce(func.sum(Movimiento.monto), 0.0))
        .filter(Movimiento.tipo == "devolucion")
        .scalar()
    )
    pagos = (
        db_sess.query(func.coalesce(func.sum(Movimiento.monto), 0.0))
        .filter(Movimiento.tipo == "pago")
        .scalar()
    )
    return {
        "clientes": int(clientes or 0),
        "ventas": float(ventas or 0),
        "cantidad_ventas": int(cantidad_ventas or 0),
        "devoluciones": float(devoluciones or 0),
        "pagos": float(pagos or 0),
    }


@core_bp.route("/admin/seleccionar_tenant/<int:tenant_id>")
@login_required
@rol_requerido("admin")
def seleccionar_tenant(tenant_id):
    tenant = db.session.get(Usuario, tenant_id)
    if tenant is None:
        abort(404)
    if tenant.rol != "cliente":
        flash("El usuario seleccionado no es un cliente.", "error")
        return redirect(url_for("core.panel"))

    session["tenant_activo"] = tenant_id
    session.pop("caja_activa_id", None)
    session.pop("caja_activa_tenant_id", None)
    session.pop("producto_qr_pendiente", None)
    flash(f"Ahora administrás el cliente {tenant.username}.", "success")
    if request.args.get("next") == "pos":
        producto_id = request.args.get("producto_id", type=int)
        if producto_id is not None and producto_id > 0:
            session["producto_qr_pendiente"] = {
                "producto_id": producto_id,
                "tenant_id": tenant_id,
            }
            return redirect(url_for("core.punto_de_venta", producto_id=producto_id))
        return redirect(url_for("core.punto_de_venta"))
    if request.args.get("next") == "producto":
        producto_id = request.args.get("producto_id", type=int)
        if producto_id is not None and producto_id > 0:
            return redirect(
                url_for(
                    "core.ver_producto_publico",
                    producto_id=producto_id,
                    tenant_id=tenant_id,
                )
            )
    if request.args.get("next") == "estadisticas":
        params = {}
        cajero_id = request.args.get("cajero_id", type=int)
        if cajero_id is not None:
            params["cajero_id"] = cajero_id
        return redirect(url_for("core.estadisticas_cajeros", **params))
    return redirect(url_for("core.panel"))


@core_bp.route("/admin/limpiar_tenant")
@login_required
@rol_requerido("admin")
def limpiar_tenant():
    session.pop("tenant_activo", None)
    session.pop("caja_activa_id", None)
    session.pop("caja_activa_tenant_id", None)
    session.pop("producto_qr_pendiente", None)
    flash("Volviste a la vista global de administrador.", "success")
    return redirect(url_for("core.panel"))


@core_bp.route("/usuarios")
@login_required
@rol_requerido("admin", "cliente", "administrador")
def usuarios():
    tenant_id = get_tenant_id()
    if current_user.rol == "admin" and tenant_id is None:
        lista_usuarios = Usuario.query.all()
    else:
        lista_usuarios = Usuario.query.filter_by(tenant_id=tenant_id).all()
    return render_template(
        "usuarios.html",
        config=current_app.config,
        user=current_user,
        usuarios=lista_usuarios,
    )


def _resumen_cupos_usuarios(tenant_id, plan):
    limite_cajeros = 6 if plan == "inventario" else 3
    limite_administradores = 2 if plan == "inventario" else 1
    cajeros = 0
    administradores_extra = 0
    if tenant_id is not None:
        cajeros = Usuario.query.filter_by(
            rol="cajero", tenant_id=tenant_id, activo=True
        ).count()
        administradores_extra = Usuario.query.filter_by(
            rol="administrador", tenant_id=tenant_id, activo=True
        ).count()
    cantidad_administradores = 1 + administradores_extra if tenant_id else 0
    return {
        "cantidad_cajeros": cajeros,
        "limite_cajeros": limite_cajeros,
        "cantidad_administradores": cantidad_administradores,
        "limite_administradores": limite_administradores,
        "puede_crear_cajero": tenant_id is not None and cajeros < limite_cajeros,
        "puede_crear_administrador": (
            tenant_id is not None
            and plan == "inventario"
            and cantidad_administradores < limite_administradores
        ),
    }


PERMISOS_ADMINISTRADOR_NEGOCIO = {
    "puede_operar_caja": "Operar caja",
    "puede_crear_productos": "Crear productos",
    "puede_gestionar_stock": "Gestionar stock",
    "puede_crear_cajeros": "Crear únicamente cajeros",
}
COLOR_MARCA_PREDETERMINADO = "#1e3a8a"


def _marca_predeterminada():
    return {
        "nombre_app": current_app.config.get("APP_NAME", "GufiGestion"),
        "logo": current_app.config.get("LOGO", "Logo_gufi.png"),
        "color_primario": COLOR_MARCA_PREDETERMINADO,
    }


def _marca_desde_formulario(form):
    marca = {
        "nombre_app": form.get("nombre_app", "").strip()
        or current_app.config.get("APP_NAME", "GufiGestion"),
        "logo": form.get("logo", "").strip()
        or current_app.config.get("LOGO", "Logo_gufi.png"),
        "color_primario": form.get("color_primario", "").strip()
        or COLOR_MARCA_PREDETERMINADO,
    }
    if len(marca["nombre_app"]) > 100 or len(marca["logo"]) > 200:
        raise ValueError("El nombre y el logo de la marca son demasiado largos.")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", marca["color_primario"]):
        raise ValueError("Seleccioná un color válido para la marca.")
    return marca


def _marca_actual_cliente(usuario_id):
    config_cliente = db.session.get(ConfiguracionCliente, usuario_id)
    if config_cliente is None:
        return _marca_predeterminada()
    return {
        "nombre_app": config_cliente.nombre_app,
        "logo": config_cliente.logo,
        "color_primario": config_cliente.color_primario,
    }


def _guardar_marca_cliente(usuario_id, marca):
    config_cliente = db.session.get(ConfiguracionCliente, usuario_id)
    if config_cliente is None:
        config_cliente = ConfiguracionCliente(id=usuario_id)
        db.session.add(config_cliente)
    config_cliente.nombre_app = marca["nombre_app"]
    config_cliente.logo = marca["logo"]
    config_cliente.color_primario = marca["color_primario"]
    return config_cliente


def _permisos_desde_formulario(form):
    if form.get("permisos_configurados") != "1" and not any(
        permiso in form for permiso in PERMISOS_ADMINISTRADOR_NEGOCIO
    ):
        return {permiso: True for permiso in PERMISOS_ADMINISTRADOR_NEGOCIO}
    if form.get("acceso_total") == "1":
        return {permiso: True for permiso in PERMISOS_ADMINISTRADOR_NEGOCIO}
    return {
        permiso: form.get(permiso) == "1" for permiso in PERMISOS_ADMINISTRADOR_NEGOCIO
    }


def _roles_disponibles_usuario(tenant_id, cupos):
    if current_user.rol == "admin" and tenant_id is None:
        return {
            "admin": "Administrador del sistema",
            "cliente": "Cliente (dueño del negocio)",
        }

    roles = {}
    if (
        tenant_id is not None
        and cupos["puede_crear_cajero"]
        and (
            current_user.rol in ("admin", "cliente")
            or (
                current_user.rol == "administrador" and current_user.puede_crear_cajeros
            )
        )
    ):
        roles["cajero"] = "Cajero"
    if (
        tenant_id is not None
        and cupos["puede_crear_administrador"]
        and current_user.rol in ("admin", "cliente")
    ):
        roles["administrador"] = "Administrador del negocio"
    return roles


def _puede_editar_cuenta(usuario):
    tenant_id = get_tenant_id()
    if current_user.rol == "admin":
        if usuario.rol == "admin":
            return False
        if tenant_id is None:
            return True
        return usuario.tenant_id == tenant_id or (
            usuario.rol == "cliente" and usuario.id == tenant_id
        )
    if current_user.rol == "cliente":
        return usuario.tenant_id == current_user.id and usuario.rol in (
            "cajero",
            "administrador",
        )
    if current_user.rol == "administrador" and current_user.puede_crear_cajeros:
        return usuario.tenant_id == current_user.tenant_id and usuario.rol == "cajero"
    return False


def _avatar_actual_para_usuario(usuario):
    avatar = usuario.avatar or DEFAULT_USER_AVATAR
    if avatar in USER_AVATARS:
        return avatar
    if avatar.startswith("uploads/avatars/"):
        return avatar
    return DEFAULT_USER_AVATAR


def _eliminar_avatar_reemplazado(avatar):
    if not avatar or not avatar.startswith("uploads/avatars/"):
        return
    filename = os.path.basename(avatar)
    if avatar != f"uploads/avatars/{filename}":
        return
    upload_folder = current_app.config.get("USER_AVATAR_UPLOAD_FOLDER")
    if not upload_folder:
        upload_folder = os.path.join(current_app.static_folder, "uploads", "avatars")
    remove_user_avatar(os.path.join(upload_folder, filename))


@core_bp.route("/usuarios/crear", methods=["GET", "POST"])
@login_required
@rol_requerido("admin", "cliente", "administrador")
def crear_usuario():
    tenant_id = get_tenant_id()
    plan = get_plan_actual()
    cupos = _resumen_cupos_usuarios(tenant_id, plan)
    roles_disponibles = _roles_disponibles_usuario(tenant_id, cupos)

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        rol = request.form.get("rol", "")
        avatar = request.form.get("avatar", DEFAULT_USER_AVATAR)
        email = request.form.get("email", "").strip()

        if not username or not password or len(username) > 50:
            flash("Completá los datos del usuario.", "error")
            return redirect(url_for("core.crear_usuario"))
        if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            flash("Ingresá un correo electrónico válido.", "error")
            return redirect(url_for("core.crear_usuario"))
        if rol not in roles_disponibles:
            flash("No tenés permiso o cupo para crear ese tipo de cuenta.", "error")
            return redirect(url_for("core.crear_usuario"))

        if Usuario.query.filter_by(username=username).first():
            flash("Ese usuario ya existe.", "error")
            return redirect(url_for("core.crear_usuario"))

        if avatar not in USER_AVATARS:
            flash("Seleccioná uno de los avatares disponibles.", "error")
            return redirect(url_for("core.crear_usuario"))

        if rol == "cliente":
            try:
                plan = normalizar_plan(request.form.get("plan", "core"))
            except ValueError:
                flash("Seleccioná un plan válido para el negocio.", "error")
                return redirect(url_for("core.crear_usuario"))
            try:
                marca = _marca_desde_formulario(request.form)
            except ValueError as error:
                flash(str(error), "error")
                return redirect(url_for("core.crear_usuario"))
        else:
            marca = None

        try:
            avatar_cargado = save_user_avatar(request.files.get("avatar_archivo"))
        except UserAvatarError as error:
            flash(str(error), "error")
            return redirect(url_for("core.crear_usuario"))
        avatar_guardado = avatar_cargado[1] if avatar_cargado else None
        permisos = (
            _permisos_desde_formulario(request.form)
            if rol == "administrador"
            else {
                permiso: rol in ("admin", "cliente")
                for permiso in PERMISOS_ADMINISTRADOR_NEGOCIO
            }
        )
        if rol == "cajero":
            permisos["puede_operar_caja"] = True
        nuevo = Usuario(
            username=username,
            rol=rol,
            tenant_id=tenant_id if rol in ("cajero", "administrador") else None,
            plan=plan,
            avatar=avatar_cargado[0] if avatar_cargado else avatar,
            nombre=request.form.get("nombre", "").strip() or None,
            apellido=request.form.get("apellido", "").strip() or None,
            email=email or None,
            telefono=request.form.get("telefono", "").strip() or None,
            legajo=request.form.get("legajo", "").strip() or None,
            **permisos,
        )
        nuevo.set_password(password)
        try:
            db.session.add(nuevo)
            db.session.flush()
            if marca is not None:
                _guardar_marca_cliente(nuevo.id, marca)
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            remove_user_avatar(avatar_guardado)
            raise

        if rol == "cliente" and request.form.get("data_demo") == "1":
            from ..demo_data import cargar_datos_demo_cliente

            try:
                cargar_datos_demo_cliente(nuevo.id)
            except (SQLAlchemyError, OSError):
                current_app.logger.exception(
                    "No se pudieron cargar los datos demo para el negocio %s",
                    nuevo.id,
                )
                flash(
                    "La cuenta se creó, pero no se pudieron cargar los datos demo.",
                    "error",
                )
            else:
                flash(
                    "Cuenta creada con clientes, productos y stock de demostración.",
                    "success",
                )
        else:
            flash(f"Usuario {username} creado correctamente.", "success")
        return redirect(url_for("core.usuarios"))

    return render_template(
        "gestionar_usuario.html",
        config=current_app.config,
        user=current_user,
        usuario=None,
        modo="crear",
        avatares=USER_AVATARS,
        nombres_avatares=AVATAR_LABELS,
        plan_actual=plan,
        tenant_id=tenant_id,
        roles_disponibles=roles_disponibles,
        permisos_nombres=PERMISOS_ADMINISTRADOR_NEGOCIO,
        permisos_actuales={permiso: True for permiso in PERMISOS_ADMINISTRADOR_NEGOCIO},
        marca_actual=_marca_predeterminada(),
        **cupos,
    )


@core_bp.route("/usuarios/<int:usuario_id>/editar", methods=["GET", "POST"])
@login_required
@rol_requerido("admin", "cliente", "administrador")
def editar_usuario(usuario_id):
    usuario = db.session.get(Usuario, usuario_id)
    if usuario is None:
        abort(404)
    if not _puede_editar_cuenta(usuario):
        abort(403)

    avatar_anterior = usuario.avatar
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        if not username:
            flash("El nombre de usuario es obligatorio.", "error")
            return redirect(url_for("core.editar_usuario", usuario_id=usuario.id))
        existente = Usuario.query.filter(
            Usuario.username == username, Usuario.id != usuario.id
        ).first()
        if existente:
            flash("Ese nombre de usuario ya está en uso.", "error")
            return redirect(url_for("core.editar_usuario", usuario_id=usuario.id))

        email = request.form.get("email", "").strip()
        if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            flash("Ingresá un correo electrónico válido.", "error")
            return redirect(url_for("core.editar_usuario", usuario_id=usuario.id))

        if usuario.rol == "cliente":
            try:
                marca = _marca_desde_formulario(request.form)
            except ValueError as error:
                flash(str(error), "error")
                return redirect(url_for("core.editar_usuario", usuario_id=usuario.id))
        else:
            marca = None

        activo_solicitado = request.form.get("activo") == "1"
        if activo_solicitado and not usuario.activo:
            tenant_cupo = usuario.tenant_id
            if usuario.rol == "cliente":
                tenant_cupo = usuario.id
            propietario_cupo = db.session.get(Usuario, tenant_cupo)
            plan_cupo = propietario_cupo.plan if propietario_cupo else get_plan_actual()
            cupos_cuenta = _resumen_cupos_usuarios(tenant_cupo, plan_cupo)
            if usuario.rol == "cajero" and not cupos_cuenta["puede_crear_cajero"]:
                flash("No hay cupos disponibles para habilitar este cajero.", "error")
                return redirect(url_for("core.editar_usuario", usuario_id=usuario.id))
            if (
                usuario.rol == "administrador"
                and not cupos_cuenta["puede_crear_administrador"]
            ):
                flash(
                    "No hay cupos disponibles para habilitar este administrador.",
                    "error",
                )
                return redirect(url_for("core.editar_usuario", usuario_id=usuario.id))

        try:
            avatar_cargado = save_user_avatar(request.files.get("avatar_archivo"))
        except UserAvatarError as error:
            flash(str(error), "error")
            return redirect(url_for("core.editar_usuario", usuario_id=usuario.id))

        avatar_seleccionado = request.form.get("avatar", "")
        if avatar_seleccionado and avatar_seleccionado not in USER_AVATARS:
            remove_user_avatar(avatar_cargado[1] if avatar_cargado else None)
            flash("Seleccioná uno de los avatares disponibles.", "error")
            return redirect(url_for("core.editar_usuario", usuario_id=usuario.id))

        usuario.username = username
        usuario.nombre = request.form.get("nombre", "").strip() or None
        usuario.apellido = request.form.get("apellido", "").strip() or None
        usuario.email = email or None
        usuario.telefono = request.form.get("telefono", "").strip() or None
        usuario.legajo = request.form.get("legajo", "").strip() or None
        usuario.activo = activo_solicitado

        password = request.form.get("password", "")
        if password:
            usuario.set_password(password)

        if avatar_cargado:
            usuario.avatar = avatar_cargado[0]
        elif avatar_seleccionado:
            usuario.avatar = avatar_seleccionado
        elif usuario.avatar not in USER_AVATARS and not (
            usuario.avatar and usuario.avatar.startswith("uploads/avatars/")
        ):
            usuario.avatar = DEFAULT_USER_AVATAR

        if usuario.rol == "administrador":
            for permiso, habilitado in _permisos_desde_formulario(request.form).items():
                setattr(usuario, permiso, habilitado)
        if marca is not None:
            _guardar_marca_cliente(usuario.id, marca)

        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            remove_user_avatar(avatar_cargado[1] if avatar_cargado else None)
            raise

        if usuario.avatar != avatar_anterior:
            _eliminar_avatar_reemplazado(avatar_anterior)
        flash(f"Cuenta de {usuario.username} actualizada.", "success")
        return redirect(url_for("core.usuarios"))

    permisos_actuales = {
        permiso: bool(getattr(usuario, permiso, False))
        for permiso in PERMISOS_ADMINISTRADOR_NEGOCIO
    }
    return render_template(
        "gestionar_usuario.html",
        config=current_app.config,
        user=current_user,
        usuario=usuario,
        modo="editar",
        avatares=USER_AVATARS,
        nombres_avatares=AVATAR_LABELS,
        avatar_actual=_avatar_actual_para_usuario(usuario),
        plan_actual=usuario.plan,
        tenant_id=get_tenant_id(),
        roles_disponibles={},
        permisos_nombres=PERMISOS_ADMINISTRADOR_NEGOCIO,
        permisos_actuales=permisos_actuales,
        marca_actual=_marca_actual_cliente(usuario.id),
    )


@core_bp.route("/clientes/configurar/<int:usuario_id>", methods=["GET", "POST"])
@login_required
@rol_requerido("admin")
def configurar_cliente(usuario_id):
    usuario = db.session.get(Usuario, usuario_id)
    if usuario is None:
        abort(404)
    if usuario.rol != "cliente":
        flash("Solo se puede configurar usuarios con rol cliente.", "error")
        return redirect(url_for("core.usuarios"))

    config_cliente = db.session.get(ConfiguracionCliente, usuario_id)
    if config_cliente is None:
        config_cliente = ConfiguracionCliente(id=usuario_id)
        db.session.add(config_cliente)
        db.session.commit()

    if request.method == "POST":
        color_primario = request.form.get("color_primario", "").strip()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color_primario):
            flash("Seleccioná un color válido para la aplicación.", "error")
            return redirect(url_for("core.configurar_cliente", usuario_id=usuario_id))
        config_cliente.nombre_app = request.form.get("nombre_app", "")
        config_cliente.logo = request.form.get("logo") or "Logo_gufi.png"
        config_cliente.color_primario = color_primario
        db.session.commit()
        flash(f"Configuración de {usuario.username} actualizada.", "success")
        return redirect(url_for("core.usuarios"))

    return render_template(
        "configurar_cliente.html",
        config=current_app.config,
        user=current_user,
        cliente=usuario,
        config_cliente=config_cliente,
    )


@core_bp.route("/clientes")
@login_required
@rol_requerido("admin", "cliente", "cajero")
def clientes():
    db_sess = get_db_session()
    try:
        _, creado = _obtener_consumidor_final(db_sess)
        if creado:
            db_sess.commit()
            if db_sess is db.session:
                db_sess.refresh(current_user._get_current_object())
        lista = (
            db_sess.query(Cliente)
            .order_by(
                Cliente.es_consumidor_final.asc(),
                Cliente.nombre,
                Cliente.apellido,
            )
            .all()
        )
    finally:
        db_sess.close()
    return render_template(
        "clientes.html", config=current_app.config, user=current_user, clientes=lista
    )


def _obtener_consumidor_final(db_sess):
    cliente = db_sess.query(Cliente).filter_by(es_consumidor_final=True).first()
    if cliente is not None:
        return cliente, False

    cliente = Cliente(
        nombre="Consumidor",
        apellido="Final",
        cuit=CONSUMIDOR_FINAL_CUIT,
        es_consumidor_final=True,
    )
    db_sess.add(cliente)
    return cliente, True


@core_bp.route("/clientes/crear", methods=["GET", "POST"])
@login_required
@rol_requerido("admin", "cliente")
def crear_cliente():
    if request.method == "POST":
        nombre = request.form.get("nombre", "").strip()
        apellido = request.form.get("apellido", "").strip()
        cuit = request.form.get("cuit", "").strip()
        direccion = request.form.get("direccion", "").strip()
        empresa = request.form.get("empresa", "").strip()
        avatar = request.form.get("avatar", DEFAULT_USER_AVATAR)

        if cuit == CONSUMIDOR_FINAL_CUIT:
            flash("Ese CUIT/CUIL está reservado para Consumidor final.", "error")
            return redirect(url_for("core.crear_cliente"))
        if avatar not in PREDEFINED_AVATARS:
            flash("Seleccioná uno de los avatares disponibles.", "error")
            return redirect(url_for("core.crear_cliente"))

        db_sess = get_db_session()
        try:
            if db_sess.query(Cliente).filter_by(cuit=cuit).first():
                flash("Ya existe un cliente con ese CUIT/CUIL.", "error")
                return redirect(url_for("core.crear_cliente"))
            nuevo = Cliente(
                nombre=nombre,
                apellido=apellido,
                cuit=cuit,
                direccion=direccion,
                empresa=empresa,
                avatar=avatar,
            )
            db_sess.add(nuevo)
            db_sess.commit()
        finally:
            db_sess.close()
        flash(f"Cliente {nombre} {apellido} creado correctamente.", "success")
        return redirect(url_for("core.clientes"))

    return render_template(
        "crear_cliente.html",
        config=current_app.config,
        user=current_user,
        avatares=PREDEFINED_AVATARS,
        nombres_avatares=AVATAR_LABELS,
    )


@core_bp.route("/clientes/<int:cliente_id>")
@login_required
@rol_requerido("admin", "cliente", "cajero")
def dashboard_cliente(cliente_id):
    db_sess = get_db_session()
    try:
        cliente = db_sess.get(Cliente, cliente_id)
        if cliente is None:
            return redirect(url_for("core.clientes"))
        consulta_movimientos = db_sess.query(Movimiento).filter_by(
            cliente_id=cliente_id
        )
        if current_user.rol != "admin":
            consulta_movimientos = _excluir_ventas_pos_de_admin(
                db_sess, consulta_movimientos
            )
        movimientos = consulta_movimientos.order_by(Movimiento.fecha.desc()).all()
        total_ventas = sum(m.monto for m in movimientos if m.tipo == "venta")
        total_devoluciones = sum(m.monto for m in movimientos if m.tipo == "devolucion")
        total_pagos = sum(m.monto for m in movimientos if m.tipo == "pago")
        return render_template(
            "dashboard_cliente.html",
            config=current_app.config,
            user=current_user,
            cliente=cliente,
            movimientos=movimientos,
            total_ventas=total_ventas,
            total_devoluciones=total_devoluciones,
            total_pagos=total_pagos,
        )
    finally:
        db_sess.close()


def _excluir_ventas_pos_de_admin(db_sess, consulta_movimientos):
    admin_ids = [
        usuario_id
        for (usuario_id,) in db.session.query(Usuario.id).filter_by(rol="admin").all()
    ]
    if not admin_ids:
        return consulta_movimientos

    admin_venta_ids = [
        venta_id
        for (venta_id,) in db_sess.query(VentaPOS.id)
        .filter(VentaPOS.cajero_id.in_(admin_ids))
        .all()
    ]
    if not admin_venta_ids:
        return consulta_movimientos

    patrones = [
        Movimiento.descripcion.like(f"Venta POS #{venta_id}:%")
        for venta_id in admin_venta_ids
    ]
    movimientos_admin_ids = [
        movimiento_id
        for (movimiento_id,) in db_sess.query(Movimiento.id)
        .filter(or_(*patrones))
        .all()
    ]
    if movimientos_admin_ids:
        return consulta_movimientos.filter(Movimiento.id.notin_(movimientos_admin_ids))
    return consulta_movimientos


IVA_POS_PORCENTAJE = Decimal("21")
CENTAVOS = Decimal("0.01")


def _pos_tiene_tenant_activo():
    if get_plan_actual() != "inventario":
        flash("El Punto de venta con cajas requiere el plan Inventario.", "error")
        return False
    if get_tenant_id() is not None:
        return True
    flash("Seleccioná un negocio para operar el punto de venta.", "error")
    return False


def _parsear_dinero(valor):
    try:
        monto = Decimal((valor or "0").replace(",", "."))
        if not monto.is_finite() or monto < 0:
            raise ValueError("El monto debe ser un número no negativo.")
        return monto.quantize(CENTAVOS, rounding=ROUND_HALF_UP)
    except InvalidOperation as error:
        raise ValueError("Ingresá un monto válido.") from error


def _parsear_porcentaje(valor):
    try:
        porcentaje = Decimal((valor or "0").replace(",", "."))
        if not porcentaje.is_finite() or porcentaje < 0 or porcentaje > 100:
            raise ValueError("El porcentaje debe estar entre 0 y 100.")
        return porcentaje.quantize(CENTAVOS, rounding=ROUND_HALF_UP)
    except InvalidOperation as error:
        raise ValueError("Ingresá un porcentaje válido.") from error


def _autorizacion_sobreventa_valida(tenant_id, password):
    if not password or tenant_id is None:
        return False

    propietario = Usuario.query.filter_by(
        id=tenant_id, rol="cliente", activo=True
    ).first()
    administradores = Usuario.query.filter_by(
        rol="administrador", tenant_id=tenant_id, activo=True
    ).all()
    supervisores = ([propietario] if propietario else []) + administradores
    return any(supervisor.check_password(password) for supervisor in supervisores)


def _efectivo_esperado(db_sess, caja):
    efectivo_ventas = (
        db_sess.query(func.coalesce(func.sum(PagoVentaPOS.monto), 0.0))
        .join(VentaPOS, VentaPOS.id == PagoVentaPOS.venta_id)
        .filter(
            VentaPOS.caja_id == caja.id,
            PagoVentaPOS.medio == "efectivo",
        )
        .scalar()
    )
    return (
        Decimal(str(caja.monto_inicial)) + Decimal(str(efectivo_ventas or 0))
    ).quantize(CENTAVOS, rounding=ROUND_HALF_UP)


def _ids_operadores_tenant(tenant_id):
    cajeros = db.session.query(Usuario.id).filter_by(rol="cajero", tenant_id=tenant_id)
    administradores = db.session.query(Usuario.id).filter_by(
        rol="administrador", tenant_id=tenant_id, puede_operar_caja=True
    )
    return [user_id for (user_id,) in cajeros.union(administradores).all()]


def _usuarios_caja_disponibles(tenant_id):
    propietario = db.session.get(Usuario, tenant_id)
    usuarios = (
        [propietario]
        if propietario and propietario.rol == "cliente" and propietario.activo
        else []
    )
    usuarios.extend(
        Usuario.query.filter_by(rol="cajero", tenant_id=tenant_id, activo=True)
        .order_by(Usuario.username)
        .all()
    )
    usuarios.extend(
        Usuario.query.filter_by(
            rol="administrador",
            tenant_id=tenant_id,
            activo=True,
            puede_operar_caja=True,
        )
        .order_by(Usuario.username)
        .all()
    )
    if current_user.rol in ("cajero", "administrador"):
        return (
            [current_user]
            if current_user.activo and current_user.puede_operar_caja
            else []
        )
    return usuarios


def _usuario_puede_operar_caja(caja):
    if current_user.rol == "admin":
        return True
    if current_user.rol in ("cajero", "administrador"):
        return caja.cajero_id == current_user.id and current_user.puede_operar_caja
    if current_user.rol == "cliente":
        ids_permitidos = [current_user.id, *_ids_operadores_tenant(current_user.id)]
        return caja.cajero_id in ids_permitidos
    return False


def _activar_caja(caja, tenant_id):
    session["caja_activa_id"] = caja.id
    session["caja_activa_tenant_id"] = tenant_id


def _caja_activa(db_sess):
    tenant_id = get_tenant_id()
    if session.get("caja_activa_tenant_id") != tenant_id:
        session.pop("caja_activa_id", None)
        session.pop("caja_activa_tenant_id", None)
        return None

    caja_id = session.get("caja_activa_id")
    caja = db_sess.get(Caja, caja_id) if caja_id else None
    if (
        caja is None
        or caja.cerrada_en is not None
        or not _usuario_puede_operar_caja(caja)
    ):
        session.pop("caja_activa_id", None)
        session.pop("caja_activa_tenant_id", None)
        return None
    return caja


def _caja_operativa(db_sess):
    caja = _caja_activa(db_sess)
    if caja is not None or current_user.rol == "admin":
        return caja

    caja = (
        db_sess.query(Caja)
        .filter_by(cajero_id=current_user.id, cerrada_en=None)
        .first()
    )
    if caja is not None:
        _activar_caja(caja, get_tenant_id())
    return caja


@core_bp.route("/cajas")
@login_required
@rol_requerido(
    "admin", "cliente", "administrador", "cajero", permiso="puede_operar_caja"
)
def cajas():
    if not _pos_tiene_tenant_activo():
        return redirect(url_for("core.panel"))

    db_sess = get_db_session()
    try:
        consulta = db_sess.query(Caja)
        if current_user.rol in ("cajero", "administrador"):
            consulta = consulta.filter_by(cajero_id=current_user.id)
        elif current_user.rol == "cliente":
            consulta = consulta.filter(
                Caja.cajero_id.in_(
                    [current_user.id, *_ids_operadores_tenant(current_user.id)]
                )
            )
        abiertas = consulta.filter(Caja.cerrada_en.is_(None)).order_by(
            Caja.abierta_en.desc()
        )
        cerradas = (
            consulta.filter(Caja.cerrada_en.is_not(None))
            .order_by(Caja.cerrada_en.desc())
            .limit(20)
            .all()
        )
        cajas_abiertas = abiertas.all()
        caja_propia = next(
            (caja for caja in cajas_abiertas if caja.cajero_id == current_user.id),
            None,
        )
        efectivo_propio = (
            _efectivo_esperado(db_sess, caja_propia) if caja_propia else None
        )
        caja_activa = _caja_operativa(db_sess)
        efectivo_activo = (
            _efectivo_esperado(db_sess, caja_activa) if caja_activa else None
        )
        registros = [
            {
                "caja": caja,
                "efectivo_esperado": _efectivo_esperado(db_sess, caja),
            }
            for caja in cajas_abiertas + cerradas
        ]
    finally:
        db_sess.close()

    return render_template(
        "cajas.html",
        config=current_app.config,
        user=current_user,
        usuarios_caja=_usuarios_caja_disponibles(get_tenant_id()),
        caja_propia=caja_propia,
        efectivo_propio=efectivo_propio,
        caja_activa=caja_activa,
        efectivo_activo=efectivo_activo,
        cajas=registros,
    )


@core_bp.route("/cajas/abrir", methods=["POST"])
@login_required
@rol_requerido(
    "admin", "cliente", "administrador", "cajero", permiso="puede_operar_caja"
)
def abrir_caja():
    if not _pos_tiene_tenant_activo():
        return redirect(url_for("core.panel"))
    try:
        cajero_id = int(request.form.get("cajero_id", ""))
    except ValueError:
        flash("Seleccioná un cajero válido.", "error")
        return redirect(url_for("core.cajas"))

    cajero_password = request.form.get("cajero_password", "")
    cajero = db.session.get(Usuario, cajero_id)
    tenant_id = get_tenant_id()
    cajero_del_tenant = bool(
        cajero
        and (
            (cajero.rol == "cliente" and cajero.id == tenant_id)
            or (
                cajero.rol in ("cajero", "administrador")
                and cajero.tenant_id == tenant_id
                and cajero.puede_operar_caja
            )
        )
    )
    if (
        not cajero_del_tenant
        or not cajero.activo
        or not cajero.check_password(cajero_password)
    ):
        flash("Cajero o contraseña incorrectos para este negocio.", "error")
        return redirect(url_for("core.cajas"))
    if current_user.rol in ("cajero", "administrador") and cajero.id != current_user.id:
        abort(403)

    try:
        monto_inicial = _parsear_dinero(request.form.get("monto_inicial"))
    except ValueError:
        flash("Ingresá un cambio inicial válido en pesos.", "error")
        return redirect(url_for("core.cajas"))

    db_sess = get_db_session()
    try:
        caja_abierta = (
            db_sess.query(Caja).filter_by(cajero_id=cajero.id, cerrada_en=None).first()
        )
        if caja_abierta is not None:
            flash("Ese cajero ya tiene una caja abierta.", "error")
            return redirect(url_for("core.cajas"))

        caja = Caja(
            cajero_id=cajero.id,
            cajero_username=cajero.username,
            monto_inicial=float(monto_inicial),
        )
        db_sess.add(caja)
        try:
            db_sess.commit()
        except IntegrityError:
            db_sess.rollback()
            flash("Ese cajero ya tiene una caja abierta.", "error")
            return redirect(url_for("core.cajas"))
        _activar_caja(caja, tenant_id)
    finally:
        db_sess.close()

    flash("Caja abierta. Ya podés iniciar el punto de venta.", "success")
    return redirect(url_for("core.punto_de_venta"))


@core_bp.route("/cajas/<int:caja_id>/cerrar", methods=["POST"])
@login_required
@rol_requerido(
    "admin", "cliente", "administrador", "cajero", permiso="puede_operar_caja"
)
def cerrar_caja(caja_id):
    if not _pos_tiene_tenant_activo():
        return redirect(url_for("core.panel"))
    try:
        efectivo_contado = _parsear_dinero(request.form.get("efectivo_contado"))
    except ValueError:
        flash("Ingresá el efectivo contado para cerrar la caja.", "error")
        return redirect(url_for("core.cajas"))

    db_sess = get_db_session()
    try:
        caja = db_sess.get(Caja, caja_id)
        if caja is None:
            abort(404)
        if not _usuario_puede_operar_caja(caja):
            abort(403)
        if caja.cerrada_en is not None:
            flash("Esa caja ya está cerrada.", "error")
            return redirect(url_for("core.cajas"))

        esperado = _efectivo_esperado(db_sess, caja)
        caja.efectivo_contado = float(efectivo_contado)
        caja.diferencia = float(efectivo_contado - esperado)
        caja.cerrada_en = utcnow_naive()
        caja.cerrada_por_id = current_user.id
        caja.cerrada_por_username = current_user.username
        db_sess.commit()
        if session.get("caja_activa_id") == caja.id:
            session.pop("caja_activa_id", None)
            session.pop("caja_activa_tenant_id", None)
        diferencia = Decimal(str(caja.diferencia)).quantize(
            CENTAVOS, rounding=ROUND_HALF_UP
        )
    finally:
        db_sess.close()

    flash(
        f"Caja cerrada. Diferencia de efectivo: "
        f"{formatear_pesos_argentinos(diferencia)}.",
        "success",
    )
    return redirect(url_for("core.cajas"))


@core_bp.route("/cajas/<int:caja_id>/seleccionar", methods=["POST"])
@login_required
@rol_requerido(
    "admin", "cliente", "administrador", "cajero", permiso="puede_operar_caja"
)
def seleccionar_caja(caja_id):
    if not _pos_tiene_tenant_activo():
        return redirect(url_for("core.panel"))

    db_sess = get_db_session()
    try:
        caja = db_sess.get(Caja, caja_id)
        if caja is None:
            abort(404)
        if caja.cerrada_en is not None:
            flash("Solo se puede seleccionar una caja abierta.", "error")
            return redirect(url_for("core.cajas"))
        if not _usuario_puede_operar_caja(caja):
            abort(403)
        _activar_caja(caja, get_tenant_id())
    finally:
        db_sess.close()

    return redirect(url_for("core.punto_de_venta"))


def _datos_estadisticas_globales_admin():
    clientes_activos = (
        Usuario.query.filter_by(rol="cliente", activo=True)
        .order_by(Usuario.username)
        .all()
    )
    cajeros = []
    totales_negocio = {}

    for negocio in clientes_activos:
        plan_negocio = normalizar_plan(negocio.plan)
        cajeros_negocio = (
            Usuario.query.filter_by(rol="cajero", tenant_id=negocio.id)
            .order_by(Usuario.username)
            .all()
            if plan_negocio == "inventario"
            else []
        )
        for cajero in cajeros_negocio:
            cajeros.append(
                {
                    "id": cajero.id,
                    "nombre": cajero.username,
                    "negocio": negocio.username,
                    "tenant_id": negocio.id,
                    "operaciones": [],
                    "ventas": 0.0,
                    "cantidad_ventas": 0,
                    "unidades": 0,
                    "diferencia_abs": 0.0,
                    "diferencia_neta": 0.0,
                    "cajas_cerradas": 0,
                }
            )
        totales_negocio[negocio.id] = {
            "id": negocio.id,
            "nombre": negocio.username,
            "plan": plan_negocio,
            "cajeros": len(cajeros_negocio),
            "clientes_registrados": 0,
            "ventas": 0.0,
            "cantidad_ventas": 0,
            "unidades": 0,
            "diferencia_abs": 0.0,
            "diferencia_neta": 0.0,
            "devoluciones": 0.0,
            "pagos": 0.0,
        }

        engine = create_engine(f"sqlite:///{get_cliente_db_path(negocio.id)}")
        try:
            db.metadata.create_all(engine)
            session_factory = sessionmaker(bind=engine)
            db_sess = session_factory()
            try:
                totales = totales_negocio[negocio.id]
                resumen_basico = _resumen_core_tenant(db_sess)
                totales["clientes_registrados"] = resumen_basico["clientes"]
                if plan_negocio == "core":
                    totales["ventas"] = resumen_basico["ventas"]
                    totales["cantidad_ventas"] = resumen_basico["cantidad_ventas"]
                    totales["devoluciones"] = resumen_basico["devoluciones"]
                    totales["pagos"] = resumen_basico["pagos"]
                    continue

                cajero_ids = [cajero.id for cajero in cajeros_negocio]
                if not cajero_ids:
                    continue
                por_id = {cajero["id"]: cajero for cajero in cajeros}
                ventas = (
                    db_sess.query(
                        VentaPOS.cajero_id,
                        func.sum(VentaPOS.total),
                        func.count(VentaPOS.id),
                    )
                    .filter(VentaPOS.cajero_id.in_(cajero_ids))
                    .group_by(VentaPOS.cajero_id)
                    .all()
                )
                for cajero_id, total, cantidad in ventas:
                    por_id[cajero_id]["ventas"] = float(total or 0)
                    por_id[cajero_id]["cantidad_ventas"] = int(cantidad or 0)

                for venta in (
                    db_sess.query(VentaPOS)
                    .filter(VentaPOS.cajero_id.in_(cajero_ids))
                    .order_by(VentaPOS.creada_en, VentaPOS.id)
                ):
                    por_id[venta.cajero_id]["operaciones"].append(
                        _operacion_dashboard(venta)
                    )

                unidades = (
                    db_sess.query(
                        VentaPOS.cajero_id,
                        func.sum(ItemVentaPOS.cantidad),
                    )
                    .join(ItemVentaPOS, ItemVentaPOS.venta_id == VentaPOS.id)
                    .filter(VentaPOS.cajero_id.in_(cajero_ids))
                    .group_by(VentaPOS.cajero_id)
                    .all()
                )
                for cajero_id, total_unidades in unidades:
                    por_id[cajero_id]["unidades"] = int(total_unidades or 0)

                diferencias = (
                    db_sess.query(
                        Caja.cajero_id,
                        func.sum(func.abs(Caja.diferencia)),
                        func.sum(Caja.diferencia),
                        func.count(Caja.id),
                    )
                    .filter(
                        Caja.cajero_id.in_(cajero_ids),
                        Caja.cerrada_en.is_not(None),
                        Caja.diferencia.is_not(None),
                    )
                    .group_by(Caja.cajero_id)
                    .all()
                )
                for cajero_id, diferencia_abs, diferencia_neta, cierres in diferencias:
                    por_id[cajero_id]["diferencia_abs"] = float(diferencia_abs or 0)
                    por_id[cajero_id]["diferencia_neta"] = float(diferencia_neta or 0)
                    por_id[cajero_id]["cajas_cerradas"] = int(cierres or 0)
            finally:
                db_sess.close()
        finally:
            engine.dispose()

        for cajero in cajeros:
            if cajero["tenant_id"] != negocio.id:
                continue
            totales = totales_negocio[negocio.id]
            totales["ventas"] += cajero["ventas"]
            totales["cantidad_ventas"] += cajero["cantidad_ventas"]
            totales["unidades"] += cajero["unidades"]
            totales["diferencia_abs"] += cajero["diferencia_abs"]
            totales["diferencia_neta"] += cajero["diferencia_neta"]

    ranking_ventas = sorted(
        (cajero for cajero in cajeros if cajero["cantidad_ventas"] > 0),
        key=lambda cajero: (-cajero["ventas"], cajero["nombre"].casefold()),
    )
    ranking_unidades = sorted(
        (cajero for cajero in cajeros if cajero["unidades"] > 0),
        key=lambda cajero: (-cajero["unidades"], cajero["nombre"].casefold()),
    )
    ranking_diferencias = sorted(
        (cajero for cajero in cajeros if cajero["cajas_cerradas"] > 0),
        key=lambda cajero: (
            cajero["diferencia_abs"],
            -cajero["cantidad_ventas"],
            cajero["nombre"].casefold(),
        ),
    )

    return {
        "clientes": list(totales_negocio.values()),
        "cajeros": sorted(
            cajeros,
            key=lambda cajero: (
                -cajero["ventas"],
                cajero["negocio"].casefold(),
                cajero["nombre"].casefold(),
            ),
        ),
        "ranking_ventas": ranking_ventas,
        "ranking_unidades": ranking_unidades,
        "ranking_diferencias": ranking_diferencias,
        "total_ventas": sum(negocio["ventas"] for negocio in totales_negocio.values()),
        "total_unidades": sum(
            negocio["unidades"] for negocio in totales_negocio.values()
        ),
        "total_diferencias": sum(
            negocio["diferencia_abs"] for negocio in totales_negocio.values()
        ),
    }


def _estadisticas_globales_admin():
    datos = _datos_estadisticas_globales_admin()
    return render_template(
        "estadisticas_globales.html",
        config=current_app.config,
        **datos,
    )


@core_bp.route("/estadisticas")
@login_required
@rol_requerido("admin", "cliente", "cajero")
def estadisticas_cajeros():
    if current_user.rol == "admin" and (
        request.args.get("general") == "1" or get_tenant_id() is None
    ):
        return _estadisticas_globales_admin()
    if get_plan_actual() != "inventario":
        flash("Las estadísticas de caja requieren el plan Inventario.", "error")
        return redirect(url_for("core.panel"))
    if not _pos_tiene_tenant_activo():
        return redirect(url_for("core.panel"))

    tenant_id = get_tenant_id()
    propietario = db.session.get(Usuario, tenant_id)
    cajeros = Usuario.query.filter_by(rol="cajero", tenant_id=tenant_id).all()
    operadores = ([propietario] if propietario else []) + cajeros
    operador_ids = {usuario.id for usuario in operadores}

    db_sess = get_db_session()
    try:
        if current_user.rol == "admin":
            operador_ids.update(
                cajero_id
                for (cajero_id,) in db_sess.query(Caja.cajero_id).distinct().all()
            )
            operador_ids.update(
                cajero_id
                for (cajero_id,) in db_sess.query(VentaPOS.cajero_id).distinct().all()
            )
            usuarios_adicionales = Usuario.query.filter(
                Usuario.id.in_(operador_ids)
            ).all()
            usuarios_por_id = {usuario.id: usuario for usuario in operadores}
            usuarios_por_id.update(
                {usuario.id: usuario for usuario in usuarios_adicionales}
            )
            operadores = list(usuarios_por_id.values())
        elif current_user.rol == "cajero":
            operadores = [current_user]
            operador_ids = {current_user.id}
        else:
            operador_ids = {
                current_user.id,
                *(usuario.id for usuario in cajeros),
            }

        usuarios_por_id = {usuario.id: usuario for usuario in operadores}
        ids = sorted(operador_ids)
        ventas_por_usuario = {}
        unidades_por_usuario = {}
        diferencias_por_usuario = {}
        if ids:
            ventas_por_usuario = {
                cajero_id: (float(total or 0), int(cantidad or 0))
                for cajero_id, total, cantidad in db_sess.query(
                    VentaPOS.cajero_id,
                    func.sum(VentaPOS.total),
                    func.count(VentaPOS.id),
                )
                .filter(VentaPOS.cajero_id.in_(ids))
                .group_by(VentaPOS.cajero_id)
                .all()
            }
            unidades_por_usuario = {
                cajero_id: int(unidades or 0)
                for cajero_id, unidades in db_sess.query(
                    VentaPOS.cajero_id,
                    func.sum(ItemVentaPOS.cantidad),
                )
                .join(ItemVentaPOS, ItemVentaPOS.venta_id == VentaPOS.id)
                .filter(VentaPOS.cajero_id.in_(ids))
                .group_by(VentaPOS.cajero_id)
                .all()
            }
            diferencias_por_usuario = {
                cajero_id: (
                    float(diferencia_abs or 0),
                    float(diferencia_neta or 0),
                    int(cantidad or 0),
                )
                for cajero_id, diferencia_abs, diferencia_neta, cantidad in db_sess.query(
                    Caja.cajero_id,
                    func.sum(func.abs(Caja.diferencia)),
                    func.sum(Caja.diferencia),
                    func.count(Caja.id),
                )
                .filter(
                    Caja.cajero_id.in_(ids),
                    Caja.cerrada_en.is_not(None),
                    Caja.diferencia.is_not(None),
                )
                .group_by(Caja.cajero_id)
                .all()
            }

        estadisticas = []
        for usuario_id in ids:
            usuario = usuarios_por_id.get(usuario_id)
            total_ventas, cantidad_ventas = ventas_por_usuario.get(usuario_id, (0.0, 0))
            diferencia_abs, diferencia_neta, cajas_cerradas = (
                diferencias_por_usuario.get(usuario_id, (0.0, 0.0, 0))
            )
            estadisticas.append(
                {
                    "id": usuario_id,
                    "nombre": usuario.username if usuario else f"Cajero #{usuario_id}",
                    "rol": usuario.rol if usuario else "inactivo",
                    "ventas": total_ventas,
                    "cantidad_ventas": cantidad_ventas,
                    "unidades": unidades_por_usuario.get(usuario_id, 0),
                    "diferencia_abs": diferencia_abs,
                    "diferencia_neta": diferencia_neta,
                    "cajas_cerradas": cajas_cerradas,
                }
            )

        operadores_disponibles = sorted(
            estadisticas, key=lambda operador: operador["nombre"].casefold()
        )
        selected_id = request.args.get("cajero_id", type=int)
        selected = next(
            (
                operador
                for operador in operadores_disponibles
                if operador["id"] == selected_id
            ),
            None,
        )
        if selected is None and operadores_disponibles:
            selected = next(
                (
                    operador
                    for operador in operadores_disponibles
                    if operador["id"] == current_user.id
                    and operador["cantidad_ventas"] > 0
                ),
                operadores_disponibles[0],
            )
            if selected["cantidad_ventas"] == 0:
                selected = next(
                    (
                        operador
                        for operador in operadores_disponibles
                        if operador["cantidad_ventas"] > 0
                    ),
                    selected,
                )
        selected_id = selected["id"] if selected else None

        zona_argentina = timezone(timedelta(hours=-3))
        hoy = datetime.now(timezone.utc).astimezone(zona_argentina).date()
        primer_dia = hoy - timedelta(days=29)
        desde_utc = (
            datetime.combine(primer_dia, datetime.min.time(), zona_argentina)
            .astimezone(timezone.utc)
            .replace(tzinfo=None)
        )
        dias = {
            (primer_dia + timedelta(days=offset)).isoformat(): {
                "ventas": 0.0,
                "operaciones": 0,
                "unidades": 0,
                "diferencia_abs": 0.0,
                "diferencia_neta": 0.0,
            }
            for offset in range(30)
        }
        if selected_id is not None:
            fecha_venta = func.date(VentaPOS.creada_en, "+3 hours")
            for dia, total, cantidad in (
                db_sess.query(
                    fecha_venta,
                    func.sum(VentaPOS.total),
                    func.count(VentaPOS.id),
                )
                .filter(
                    VentaPOS.cajero_id == selected_id,
                    VentaPOS.creada_en >= desde_utc,
                )
                .group_by(fecha_venta)
                .all()
            ):
                if dia in dias:
                    dias[dia]["ventas"] = float(total or 0)
                    dias[dia]["operaciones"] = int(cantidad or 0)

            for dia, unidades in (
                db_sess.query(fecha_venta, func.sum(ItemVentaPOS.cantidad))
                .join(ItemVentaPOS, ItemVentaPOS.venta_id == VentaPOS.id)
                .filter(
                    VentaPOS.cajero_id == selected_id,
                    VentaPOS.creada_en >= desde_utc,
                )
                .group_by(fecha_venta)
                .all()
            ):
                if dia in dias:
                    dias[dia]["unidades"] = int(unidades or 0)

            fecha_cierre = func.date(Caja.cerrada_en, "+3 hours")
            for dia, diferencia_abs, diferencia_neta in (
                db_sess.query(
                    fecha_cierre,
                    func.sum(func.abs(Caja.diferencia)),
                    func.sum(Caja.diferencia),
                )
                .filter(
                    Caja.cajero_id == selected_id,
                    Caja.cerrada_en >= desde_utc,
                )
                .group_by(fecha_cierre)
                .all()
            ):
                if dia in dias:
                    dias[dia]["diferencia_abs"] = float(diferencia_abs or 0)
                    dias[dia]["diferencia_neta"] = float(diferencia_neta or 0)

        fecha_parametro = request.args.get("dia")
        if fecha_parametro:
            try:
                fecha_seleccionada = date.fromisoformat(fecha_parametro)
            except ValueError:
                abort(400)
            if fecha_seleccionada.isoformat() != fecha_parametro:
                abort(400)
        else:
            dia_mas_reciente = next(
                (
                    dia
                    for dia, datos in reversed(list(dias.items()))
                    if datos["operaciones"]
                ),
                None,
            )
            fecha_seleccionada = (
                date.fromisoformat(dia_mas_reciente) if dia_mas_reciente else hoy
            )

        puede_ver_detalle = current_user.rol in ("admin", "cliente")
        operaciones_dia = []
        etapas_flujo = [
            {"id": "cobro_pendiente", "titulo": "Cobro pendiente", "operaciones": []},
            {"id": "caja_abierta", "titulo": "En caja abierta", "operaciones": []},
            {"id": "caja_cerrada", "titulo": "Caja cerrada", "operaciones": []},
        ]
        if puede_ver_detalle and selected_id is not None:
            inicio_dia_utc = (
                datetime.combine(
                    fecha_seleccionada, datetime.min.time(), zona_argentina
                )
                .astimezone(timezone.utc)
                .replace(tzinfo=None)
            )
            fin_dia_utc = (
                datetime.combine(
                    fecha_seleccionada + timedelta(days=1),
                    datetime.min.time(),
                    zona_argentina,
                )
                .astimezone(timezone.utc)
                .replace(tzinfo=None)
            )
            ventas_dia = (
                db_sess.query(VentaPOS)
                .filter(
                    VentaPOS.cajero_id == selected_id,
                    VentaPOS.creada_en >= inicio_dia_utc,
                    VentaPOS.creada_en < fin_dia_utc,
                )
                .order_by(VentaPOS.creada_en, VentaPOS.id)
                .all()
            )
            etapas_por_id = {etapa["id"]: etapa for etapa in etapas_flujo}
            for venta in ventas_dia:
                cliente = venta.cliente
                nombre_cliente = (
                    f"{cliente.nombre} {cliente.apellido}".strip()
                    if cliente
                    else "Cliente no disponible"
                )
                total_pagado = sum(
                    (Decimal(str(pago.monto)) for pago in venta.pagos),
                    Decimal("0"),
                )
                cobro_confirmado = total_pagado >= Decimal(str(venta.total))
                caja_cerrada = bool(venta.caja and venta.caja.cerrada_en)
                etapa_id = (
                    "cobro_pendiente"
                    if not cobro_confirmado
                    else "caja_cerrada" if caja_cerrada else "caja_abierta"
                )
                operacion = {
                    "id": venta.id,
                    "hora": venta.creada_en + timedelta(hours=3),
                    "cliente": nombre_cliente,
                    "cajero": venta.cajero_username,
                    "total": venta.total,
                    "total_pagado": float(total_pagado),
                    "estado": (
                        "Cobro pendiente"
                        if not cobro_confirmado
                        else "Caja cerrada" if caja_cerrada else "Caja abierta"
                    ),
                    "productos": [
                        {
                            "nombre": item.producto_nombre,
                            "cantidad": item.cantidad,
                            "subtotal": item.subtotal,
                        }
                        for item in venta.items
                    ],
                    "pagos": [
                        {"medio": pago.medio, "monto": pago.monto}
                        for pago in venta.pagos
                    ],
                }
                operaciones_dia.append(operacion)
                etapas_por_id[etapa_id]["operaciones"].append(operacion)

        ranking_cajeros = sorted(
            (operador for operador in estadisticas if operador["rol"] == "cajero"),
            key=lambda operador: (
                -operador["ventas"],
                operador["nombre"].casefold(),
            ),
        )
        ranking_ventas = sorted(
            [
                operador
                for operador in ranking_cajeros
                if operador["cantidad_ventas"] > 0
            ],
            key=lambda operador: (-operador["ventas"], operador["nombre"].casefold()),
        )
        ranking_unidades = sorted(
            [operador for operador in ranking_cajeros if operador["unidades"] > 0],
            key=lambda operador: (-operador["unidades"], operador["nombre"].casefold()),
        )
        ranking_diferencias = sorted(
            [
                operador
                for operador in ranking_cajeros
                if operador["cajas_cerradas"] > 0
            ],
            key=lambda operador: (
                operador["diferencia_abs"],
                -operador["cantidad_ventas"],
                operador["nombre"].casefold(),
            ),
        )
    finally:
        db_sess.close()

    return render_template(
        "estadisticas_cajeros.html",
        config=current_app.config,
        user=current_user,
        estadisticas=estadisticas,
        ranking_cajeros=ranking_cajeros,
        operadores=operadores_disponibles,
        seleccionado=selected,
        dias=list(dias.items()),
        ranking_ventas=ranking_ventas,
        ranking_unidades=ranking_unidades,
        ranking_diferencias=ranking_diferencias,
        puede_ver_ranking=current_user.rol == "admin",
        puede_ver_detalle=puede_ver_detalle,
        fecha_seleccionada=fecha_seleccionada.isoformat(),
        operaciones_dia=operaciones_dia,
        etapas_flujo=etapas_flujo,
    )


@core_bp.route("/punto-de-venta")
@login_required
@rol_requerido(
    "admin", "cliente", "administrador", "cajero", permiso="puede_operar_caja"
)
def punto_de_venta():
    if not _pos_tiene_tenant_activo():
        return redirect(url_for("core.panel"))

    tenant_id = get_tenant_id()
    producto_id_inicial = request.args.get("producto_id", type=int)
    pendiente = session.get("producto_qr_pendiente")
    if producto_id_inicial is None and isinstance(pendiente, dict):
        if pendiente.get("tenant_id") == tenant_id:
            producto_id_inicial = pendiente.get("producto_id")
        else:
            session.pop("producto_qr_pendiente", None)

    db_sess = get_db_session()
    try:
        caja = _caja_operativa(db_sess)
        if caja is None:
            if producto_id_inicial and producto_id_inicial > 0:
                session["producto_qr_pendiente"] = {
                    "producto_id": producto_id_inicial,
                    "tenant_id": tenant_id,
                }
            flash("Abrí o seleccioná una caja antes de iniciar una venta.", "error")
            return redirect(url_for("core.cajas"))

        cliente_consumidor_final, consumidor_final_creado = _obtener_consumidor_final(
            db_sess
        )
        if consumidor_final_creado:
            db_sess.commit()
            db_sess.refresh(caja)
            if db_sess is db.session:
                # The shared session also expires Flask-Login's user on commit.
                db_sess.refresh(current_user._get_current_object())
        clientes_lista = (
            db_sess.query(Cliente)
            .order_by(Cliente.es_consumidor_final.desc(), Cliente.nombre)
            .all()
        )
        almacenes_lista = db_sess.query(Almacen).order_by(Almacen.nombre).all()
        productos_en_almacen = (
            db_sess.query(ProductoAlmacen)
            .join(Producto)
            .options(
                joinedload(ProductoAlmacen.producto),
                joinedload(ProductoAlmacen.almacen),
            )
            .filter(Producto.activo.is_(True))
            .order_by(Producto.nombre, ProductoAlmacen.almacen_id)
            .all()
        )
        almacen_id_inicial = None
        if producto_id_inicial is not None:
            opciones_producto = [
                item
                for item in productos_en_almacen
                if item.producto_id == producto_id_inicial
            ]
            if opciones_producto:
                almacen_id_inicial = max(
                    opciones_producto,
                    key=lambda item: (item.cantidad, -item.almacen_id),
                ).almacen_id
                session.pop("producto_qr_pendiente", None)
            else:
                flash(
                    "El producto escaneado no tiene stock cargado para vender.",
                    "warning",
                )
                session.pop("producto_qr_pendiente", None)
        efectivo_esperado = _efectivo_esperado(db_sess, caja)
    finally:
        db_sess.close()

    return render_template(
        "punto_de_venta.html",
        config=current_app.config,
        user=current_user,
        caja=caja,
        efectivo_esperado=efectivo_esperado,
        clientes=clientes_lista,
        almacenes=almacenes_lista,
        productos_en_almacen=productos_en_almacen,
        producto_id_inicial=producto_id_inicial if almacen_id_inicial else None,
        almacen_id_inicial=almacen_id_inicial,
        tenant_id=tenant_id,
    )


@core_bp.route("/punto-de-venta/qr/decodificar", methods=["POST"])
@login_required
@rol_requerido(
    "admin", "cliente", "administrador", "cajero", permiso="puede_operar_caja"
)
def decodificar_qr_producto_pos():
    if not _pos_tiene_tenant_activo():
        return jsonify({"error": "No hay un negocio activo para escanear."}), 403

    archivo = request.files.get("imagen")
    if archivo is None:
        return jsonify({"error": "Seleccioná una foto del código QR."}), 400

    imagen_bytes = archivo.stream.read(8 * 1024 * 1024 + 1)
    if len(imagen_bytes) > 8 * 1024 * 1024:
        return jsonify({"error": "La foto supera el límite de 8 MB."}), 413

    from PIL import Image, UnidentifiedImageError
    import zxingcpp

    try:
        imagen = Image.open(BytesIO(imagen_bytes))
        if imagen.width * imagen.height > 16_000_000:
            return (
                jsonify({"error": "La resolución de la foto es demasiado grande."}),
                413,
            )
        imagen.load()
        codigos = zxingcpp.read_barcodes(imagen.convert("RGB"))
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
    ):
        return jsonify({"error": "No se pudo leer la imagen seleccionada."}), 400

    tenant_id = get_tenant_id()
    for codigo in codigos:
        url_qr = urlsplit(codigo.text)
        coincidencia = re.fullmatch(r"/producto/([1-9]\d*)/?", url_qr.path)
        parametros = parse_qs(url_qr.query)
        tenant_qr = (
            parametros.get("tenant_id") or parametros.get("tenat_id") or [None]
        )[0]
        if (
            coincidencia
            and tenant_qr == str(tenant_id)
            and _producto_publico(int(coincidencia.group(1)), tenant_id) is not None
        ):
            return jsonify({"value": codigo.text})

    return jsonify({"error": "No se encontró un QR de producto de este negocio."}), 422


@core_bp.route("/punto-de-venta/registrar", methods=["POST"])
@login_required
@rol_requerido(
    "admin", "cliente", "administrador", "cajero", permiso="puede_operar_caja"
)
def registrar_venta_pos():
    if not _pos_tiene_tenant_activo():
        return redirect(url_for("core.panel"))

    try:
        cliente_id = int(request.form.get("cliente_id", ""))
        items_form = json.loads(request.form.get("items_json", ""))
    except (ValueError, json.JSONDecodeError, TypeError):
        flash("Seleccioná un cliente y agregá productos válidos.", "error")
        return redirect(url_for("core.punto_de_venta"))

    if not isinstance(items_form, list) or not items_form or len(items_form) > 100:
        flash("Agregá entre 1 y 100 productos a la venta.", "error")
        return redirect(url_for("core.punto_de_venta"))

    cantidades = {}
    try:
        for item in items_form:
            if not isinstance(item, dict):
                raise ValueError
            producto_id = item.get("producto_id")
            almacen_id = item.get("almacen_id")
            cantidad = item.get("cantidad")
            if any(
                not isinstance(value, int) or isinstance(value, bool) or value < 1
                for value in (producto_id, almacen_id, cantidad)
            ):
                raise ValueError
            clave = (almacen_id, producto_id)
            cantidades[clave] = cantidades.get(clave, 0) + cantidad
            if cantidades[clave] > 10000:
                raise ValueError
    except ValueError:
        flash("Revisá los productos y cantidades de la venta.", "error")
        return redirect(url_for("core.punto_de_venta"))

    try:
        debito = _parsear_dinero(request.form.get("debito"))
        efectivo_entregado = _parsear_dinero(request.form.get("efectivo_entregado"))
        descuento_porcentaje = _parsear_porcentaje(
            request.form.get("descuento_porcentaje")
        )
        descuento_fijo = _parsear_dinero(request.form.get("descuento_fijo"))
    except ValueError:
        flash("Ingresá importes válidos para el pago y los descuentos.", "error")
        return redirect(url_for("core.punto_de_venta"))

    if descuento_porcentaje > 0 and descuento_fijo > 0:
        flash("Elegí un descuento porcentual o un importe fijo, no ambos.", "error")
        return redirect(url_for("core.punto_de_venta"))

    incluir_iva_valores = request.form.getlist("incluir_iva")
    incluir_iva_valor = incluir_iva_valores[-1] if incluir_iva_valores else "1"
    if incluir_iva_valor not in ("0", "1"):
        flash("La opción de IVA no es válida.", "error")
        return redirect(url_for("core.punto_de_venta"))
    incluir_iva = incluir_iva_valor == "1"

    db_sess = get_db_session()
    try:
        caja = _caja_operativa(db_sess)
        if caja is None:
            flash("Seleccioná una caja abierta antes de registrar la venta.", "error")
            return redirect(url_for("core.cajas"))
        if db_sess.get(Cliente, cliente_id) is None:
            flash("Seleccioná un cliente válido.", "error")
            return redirect(url_for("core.punto_de_venta"))

        lineas = []
        subtotal = Decimal("0.00")
        requiere_autorizacion = False
        for (almacen_id, producto_id), cantidad in cantidades.items():
            asignacion = (
                db_sess.query(ProductoAlmacen)
                .join(Producto)
                .options(
                    joinedload(ProductoAlmacen.producto),
                    joinedload(ProductoAlmacen.almacen),
                )
                .filter(
                    ProductoAlmacen.almacen_id == almacen_id,
                    ProductoAlmacen.producto_id == producto_id,
                    Producto.activo.is_(True),
                )
                .first()
            )
            if asignacion is None:
                flash("Un producto ya no está disponible en el almacén.", "error")
                return redirect(url_for("core.punto_de_venta"))
            if asignacion.cantidad < cantidad:
                requiere_autorizacion = True
            precio = Decimal(str(asignacion.producto.precio)).quantize(
                CENTAVOS, rounding=ROUND_HALF_UP
            )
            if precio < 0:
                flash("El precio de un producto no es válido.", "error")
                return redirect(url_for("core.punto_de_venta"))
            subtotal_linea = (precio * cantidad).quantize(
                CENTAVOS, rounding=ROUND_HALF_UP
            )
            subtotal += subtotal_linea
            lineas.append(
                {
                    "asignacion": asignacion,
                    "producto_id": producto_id,
                    "almacen_id": almacen_id,
                    "cantidad": cantidad,
                    "precio": precio,
                    "subtotal": subtotal_linea,
                    "stock_disponible": asignacion.cantidad,
                }
            )

        if requiere_autorizacion and not _autorizacion_sobreventa_valida(
            get_tenant_id(), request.form.get("supervisor_password", "")
        ):
            flash(
                "Stock insuficiente. Se requiere la clave válida del dueño o "
                "administrador del negocio para autorizar la sobreventa.",
                "error",
            )
            return redirect(url_for("core.punto_de_venta"))

        if descuento_fijo > subtotal:
            flash("El descuento fijo no puede superar el subtotal neto.", "error")
            return redirect(url_for("core.punto_de_venta"))
        descuento = descuento_fijo or (
            subtotal * descuento_porcentaje / Decimal("100")
        ).quantize(CENTAVOS, rounding=ROUND_HALF_UP)
        subtotal_con_descuento = subtotal - descuento
        iva_porcentaje = IVA_POS_PORCENTAJE if incluir_iva else Decimal("0")
        iva = (subtotal_con_descuento * iva_porcentaje / Decimal("100")).quantize(
            CENTAVOS, rounding=ROUND_HALF_UP
        )
        total = subtotal_con_descuento + iva
        if debito > total:
            flash("El importe de débito no puede superar el total.", "error")
            return redirect(url_for("core.punto_de_venta"))
        efectivo_aplicado = total - debito
        if efectivo_entregado < efectivo_aplicado:
            flash(
                "El efectivo recibido más el débito debe cubrir el total.",
                "error",
            )
            return redirect(url_for("core.punto_de_venta"))
        cambio = efectivo_entregado - efectivo_aplicado

        for linea in lineas:
            consulta_stock = db_sess.query(ProductoAlmacen).filter(
                ProductoAlmacen.almacen_id == linea["almacen_id"],
                ProductoAlmacen.producto_id == linea["producto_id"],
            )
            if requiere_autorizacion:
                consulta_stock = consulta_stock.filter(
                    ProductoAlmacen.cantidad == linea["stock_disponible"]
                )
            else:
                consulta_stock = consulta_stock.filter(
                    ProductoAlmacen.cantidad >= linea["cantidad"]
                )
            stock_actualizado = consulta_stock.update(
                {
                    ProductoAlmacen.cantidad: (
                        ProductoAlmacen.cantidad - linea["cantidad"]
                    )
                },
                synchronize_session=False,
            )
            if stock_actualizado != 1:
                db_sess.rollback()
                flash(
                    "El stock cambió durante la venta. Actualizá e intentá de nuevo.",
                    "error",
                )
                return redirect(url_for("core.punto_de_venta"))

        venta = VentaPOS(
            caja_id=caja.id,
            cliente_id=cliente_id,
            cajero_id=caja.cajero_id,
            cajero_username=caja.cajero_username,
            subtotal=float(subtotal),
            descuento=float(descuento),
            iva_porcentaje=float(iva_porcentaje),
            iva=float(iva),
            total=float(total),
            efectivo_entregado=float(efectivo_entregado),
            cambio=float(cambio),
        )
        db_sess.add(venta)
        db_sess.flush()

        for linea in lineas:
            asignacion = linea["asignacion"]
            db_sess.add(
                ItemVentaPOS(
                    venta_id=venta.id,
                    producto_id=linea["producto_id"],
                    almacen_id=linea["almacen_id"],
                    producto_nombre=asignacion.producto.nombre,
                    cantidad=linea["cantidad"],
                    precio_unitario=float(linea["precio"]),
                    subtotal=float(linea["subtotal"]),
                )
            )
        if efectivo_aplicado > 0:
            db_sess.add(
                PagoVentaPOS(
                    venta_id=venta.id,
                    medio="efectivo",
                    monto=float(efectivo_aplicado),
                )
            )
        if debito > 0:
            db_sess.add(
                PagoVentaPOS(venta_id=venta.id, medio="debito", monto=float(debito))
            )

        resumen_productos = ", ".join(
            f"{linea['asignacion'].producto.nombre} x {linea['cantidad']}"
            for linea in lineas
        )
        detalle_impuestos = "IVA 21% incluido." if incluir_iva else "Venta sin IVA."
        db_sess.add(
            Movimiento(
                cliente_id=cliente_id,
                tipo="venta",
                monto=float(total),
                descripcion=(
                    f"Venta POS #{venta.id}: {resumen_productos}. "
                    f"{detalle_impuestos}"
                )[:200],
            )
        )
        db_sess.commit()
        venta_id = venta.id
        efectivo_esperado = _efectivo_esperado(db_sess, caja)
    finally:
        db_sess.close()

    flash(
        f"Venta #{venta_id} registrada. Cambio: "
        f"{formatear_pesos_argentinos(cambio)}. Efectivo esperado en caja: "
        f"{formatear_pesos_argentinos(efectivo_esperado)}.",
        "success",
    )
    return redirect(url_for("core.punto_de_venta"))


@core_bp.route("/vender")
@login_required
@rol_requerido(
    "admin", "cliente", "administrador", "cajero", permiso="puede_operar_caja"
)
def vender():
    return redirect(url_for("core.punto_de_venta"))


@core_bp.route("/vender/registrar", methods=["POST"])
@login_required
@rol_requerido(
    "admin", "cliente", "administrador", "cajero", permiso="puede_operar_caja"
)
def registrar_venta():
    flash("Usá el Punto de venta y registrá la operación en una caja abierta.", "error")
    return redirect(url_for("core.punto_de_venta"))


@core_bp.route("/productos")
@login_required
def productos():
    db_sess = get_db_session()
    try:
        lista = (
            db_sess.query(Producto).filter_by(activo=True).order_by(Producto.id).all()
        )
    finally:
        db_sess.close()
    return render_template(
        "productos.html",
        config=current_app.config,
        user=current_user,
        productos=lista,
        paginas_productos=max(1, (len(lista) + 9) // 10),
        tenant_id=get_tenant_id(),
    )


@core_bp.route("/producto/<int:producto_id>")
def ver_producto_publico(producto_id):
    tenant_id = _tenant_id_de_qr()
    producto = _producto_publico(producto_id, tenant_id)
    if producto is None:
        abort(404)

    puede_operar_punto_de_venta = bool(
        current_user.is_authenticated
        and tenant_id is not None
        and current_user.rol in ("admin", "cliente", "administrador", "cajero")
        and current_user.puede_operar_caja
        and get_tenant_id() == tenant_id
        and get_plan_actual() == "inventario"
    )
    caja_abierta = False
    if puede_operar_punto_de_venta:
        db_sess = get_db_session()
        try:
            caja_abierta = _caja_operativa(db_sess) is not None
        finally:
            db_sess.close()

    return render_template(
        "producto_publico.html",
        config=current_app.config,
        producto=producto,
        tenant_id=tenant_id,
        puede_operar_punto_de_venta=puede_operar_punto_de_venta,
        caja_abierta=caja_abierta,
        puede_seleccionar_negocio=(
            current_user.is_authenticated
            and current_user.rol == "admin"
            and tenant_id is not None
            and get_tenant_id() != tenant_id
        ),
    )


@core_bp.route("/producto/<int:producto_id>/agregar", methods=["POST"])
@login_required
@rol_requerido(
    "admin", "cliente", "administrador", "cajero", permiso="puede_operar_caja"
)
def agregar_producto_qr(producto_id):
    tenant_id = _tenant_id_de_qr()
    if _producto_publico(producto_id, tenant_id) is None:
        abort(404)

    if (
        current_user.rol == "admin"
        and tenant_id is not None
        and get_tenant_id() != tenant_id
    ):
        return redirect(
            url_for(
                "core.seleccionar_tenant",
                tenant_id=tenant_id,
                next="pos",
                producto_id=producto_id,
            )
        )
    if (
        tenant_id is None
        or get_tenant_id() != tenant_id
        or get_plan_actual() != "inventario"
        or not current_user.puede_operar_caja
    ):
        abort(403)

    db_sess = get_db_session()
    try:
        caja = _caja_operativa(db_sess)
    finally:
        db_sess.close()
    if caja is None:
        session["producto_qr_pendiente"] = {
            "producto_id": producto_id,
            "tenant_id": tenant_id,
        }
        flash("Abrí o seleccioná una caja para agregar el producto.", "warning")
        return redirect(url_for("core.cajas"))

    return redirect(url_for("core.punto_de_venta", producto_id=producto_id))


@core_bp.route("/productos/<int:producto_id>/qr")
@login_required
def qr_producto(producto_id):
    tenant_id = _tenant_id_de_qr()
    producto = _producto_publico(producto_id, tenant_id)
    if producto is None:
        abort(404)

    url_producto = _url_producto_publico_qr(producto_id, tenant_id)
    codigo = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    codigo.add_data(url_producto)
    codigo.make(fit=True)
    imagen = codigo.make_image(image_factory=SvgPathImage)
    salida = BytesIO()
    imagen.save(salida)
    respuesta = Response(salida.getvalue(), mimetype="image/svg+xml")
    respuesta.headers["Cache-Control"] = "private, max-age=3600"
    return respuesta


@core_bp.route("/productos/crear", methods=["GET", "POST"])
@login_required
@rol_requerido("admin", "cliente", "administrador", permiso="puede_crear_productos")
def crear_producto():
    if request.method == "POST":
        nombre = request.form.get("nombre", "").strip()
        descripcion = request.form.get("descripcion", "").strip()
        imagen = request.form.get("imagen") or "producto_generico.png"
        try:
            precio = Decimal(request.form.get("precio", "0").replace(",", "."))
        except InvalidOperation:
            flash("Ingresá un precio válido en pesos argentinos.", "error")
            return redirect(url_for("core.crear_producto"))
        if not nombre or not precio.is_finite() or precio < 0:
            flash("Revisá el nombre y el precio del producto.", "error")
            return redirect(url_for("core.crear_producto"))
        precio = precio.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        try:
            imagen_cargada = save_product_image(request.files.get("imagen_archivo"))
        except ProductImageError as error:
            flash(str(error), "error")
            return redirect(url_for("core.crear_producto"))
        imagen_guardada = imagen_cargada[1] if imagen_cargada else None
        if imagen_cargada:
            imagen = imagen_cargada[0]

        db_sess = get_db_session()
        try:
            nuevo = Producto(
                nombre=nombre,
                descripcion=descripcion or None,
                precio=float(precio),
                imagen=imagen,
            )
            db_sess.add(nuevo)
            db_sess.commit()
        except SQLAlchemyError:
            db_sess.rollback()
            remove_product_image(imagen_guardada)
            raise
        finally:
            db_sess.close()
        flash(f"Producto {nombre} creado correctamente.", "success")
        return redirect(url_for("core.productos"))

    return render_template(
        "crear_producto.html", config=current_app.config, user=current_user
    )


@core_bp.route("/productos/editar/<int:producto_id>", methods=["GET", "POST"])
@login_required
@rol_requerido("admin", "cliente")
def editar_producto(producto_id):
    db_sess = get_db_session()
    try:
        producto = db_sess.get(Producto, producto_id)
        if producto is None:
            return redirect(url_for("core.productos"))
        if request.method == "POST":
            nombre = request.form.get("nombre", "").strip()
            try:
                precio = Decimal(request.form.get("precio", "0").replace(",", "."))
            except InvalidOperation:
                flash("Ingresá un precio válido en pesos argentinos.", "error")
                return redirect(
                    url_for("core.editar_producto", producto_id=producto_id)
                )
            if not nombre or not precio.is_finite() or precio < 0:
                flash("Revisá el nombre y el precio del producto.", "error")
                return redirect(
                    url_for("core.editar_producto", producto_id=producto_id)
                )
            precio = precio.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

            try:
                imagen_cargada = save_product_image(request.files.get("imagen_archivo"))
            except ProductImageError as error:
                flash(str(error), "error")
                return redirect(
                    url_for("core.editar_producto", producto_id=producto_id)
                )
            imagen_guardada = imagen_cargada[1] if imagen_cargada else None
            try:
                producto.nombre = nombre
                producto.descripcion = (
                    request.form.get("descripcion", "").strip() or None
                )
                producto.precio = float(precio)
                producto.imagen = (
                    imagen_cargada[0]
                    if imagen_cargada
                    else request.form.get("imagen") or producto.imagen
                )
                db_sess.commit()
            except SQLAlchemyError:
                db_sess.rollback()
                remove_product_image(imagen_guardada)
                raise
            flash("Producto actualizado correctamente.", "success")
            return redirect(url_for("core.productos"))
        return render_template(
            "editar_producto.html",
            config=current_app.config,
            user=current_user,
            producto=producto,
        )
    finally:
        db_sess.close()


@core_bp.route("/productos/eliminar/<int:producto_id>", methods=["POST"])
@login_required
@rol_requerido("admin", "cliente")
def eliminar_producto(producto_id):
    db_sess = get_db_session()
    try:
        producto = db_sess.get(Producto, producto_id)
        if producto is None:
            return redirect(url_for("core.productos"))
        nombre = producto.nombre
        registro = ProductoEliminado(
            producto_id=producto.id,
            nombre=producto.nombre,
            descripcion=producto.descripcion,
            precio=producto.precio,
            imagen=producto.imagen,
            eliminado_por_id=current_user.id,
        )
        db_sess.add(registro)
        producto.activo = False
        db_sess.commit()
    finally:
        db_sess.close()
    flash(f"Producto {nombre} eliminado y registrado.", "success")
    return redirect(url_for("core.productos"))


@core_bp.route("/productos/eliminados")
@login_required
@rol_requerido("admin", "cliente")
def productos_eliminados():
    db_sess = get_db_session()
    try:
        lista = (
            db_sess.query(ProductoEliminado)
            .order_by(ProductoEliminado.fecha_eliminacion.desc())
            .all()
        )
    finally:
        db_sess.close()
    return render_template(
        "productos_eliminados.html",
        config=current_app.config,
        user=current_user,
        eliminados=lista,
    )


@core_bp.route("/juego")
@login_required
def juego():
    return render_template("juego.html", config=current_app.config, user=current_user)


@core_bp.route("/juego/guardar", methods=["POST"])
@login_required
def guardar_puntaje():
    data = request.get_json()
    if not isinstance(data, dict):
        return jsonify({"error": "Se esperaba un objeto JSON."}), 400
    puntaje = data.get("puntaje", 0)
    db_sess = get_db_session()
    try:
        nuevo = Puntaje(usuario_id=current_user.id, puntaje=puntaje)
        db_sess.add(nuevo)
        db_sess.commit()
    finally:
        db_sess.close()
    return jsonify({"status": "ok", "puntaje": puntaje})


@core_bp.route("/juego/ranking")
@login_required
def ranking():
    db_sess = get_db_session()
    try:
        scores = db_sess.query(Puntaje).order_by(Puntaje.puntaje.desc()).limit(10).all()
        user_ids = {score.usuario_id for score in scores}
        usernames = {
            usuario.id: usuario.username
            for usuario in Usuario.query.filter(Usuario.id.in_(user_ids)).all()
        }
        top = [
            {
                "username": usernames.get(score.usuario_id, "Usuario desconocido"),
                "puntaje": score.puntaje,
                "fecha": score.fecha,
            }
            for score in scores
        ]
    finally:
        db_sess.close()
    return render_template(
        "ranking.html", config=current_app.config, user=current_user, top=top
    )
