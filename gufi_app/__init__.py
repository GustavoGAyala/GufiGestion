import os
from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    jsonify,
    session,
)
from flask_login import (
    LoginManager,
    login_user,
    logout_user,
    login_required,
    current_user,
)
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from .models import (
    db,
    Usuario,
    Cliente,
    Producto,
    Movimiento,
    Puntaje,
    ProductoEliminado,
    ConfiguracionCliente,
)
from functools import wraps
import random

login_manager = LoginManager()

# Ruta base donde se guardan las bases de datos de los clientes
DB_FOLDER = os.path.join(os.path.dirname(__file__), "..", "instance", "clientes")


# ⚠️ IMPORTANTE: El user_loader se define AQUÍ, fuera de create_app, para que no se pierda en los reinicios
@login_manager.user_loader
def load_user(user_id):
    return Usuario.query.get(int(user_id))


def create_app():
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object("config.Config")

    # La base de datos principal (compartida) se usa para autenticación y gestión de tenants
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(
        app.instance_path, "gufigestion.db"
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"pool_pre_ping": True}

    db.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "login"
    login_manager.login_message = "Tenés que iniciar sesión para entrar."

    # Asegurar que exista la carpeta de bases de datos de clientes
    os.makedirs(DB_FOLDER, exist_ok=True)

    # ---------- DECORADOR DE ROLES ----------
    def rol_requerido(*roles):
        def decorator(f):
            @wraps(f)
            def decorated_function(*args, **kwargs):
                if not current_user.is_authenticated or current_user.rol not in roles:
                    flash("No tenés permiso para acceder a esta sección.", "error")
                    return redirect(url_for("panel"))
                return f(*args, **kwargs)

            return decorated_function

        return decorator

    # ---------- GESTIÓN DINÁMICA DE BASE DE DATOS POR CLIENTE ----------
    def get_cliente_db_path(tenant_id):
        """Devuelve la ruta al archivo .db del cliente."""
        return os.path.join(DB_FOLDER, f"cliente_{tenant_id}.db")

    def get_db_session():
        """
        Devuelve una sesión de base de datos para el tenant actual.
        Si no hay tenant (admin global), devuelve la sesión principal.
        """
        tenant_id = get_tenant_id()
        if tenant_id:
            db_path = get_cliente_db_path(tenant_id)
            engine = create_engine(f"sqlite:///{db_path}")
            Session = sessionmaker(bind=engine)
            return Session()
        else:
            return db.session

    def init_cliente_db(tenant_id):
        """Crea las tablas en la base de datos de un cliente nuevo."""
        db_path = get_cliente_db_path(tenant_id)
        engine = create_engine(f"sqlite:///{db_path}")
        db.metadata.create_all(engine)

    def get_tenant_id():
        if not current_user.is_authenticated:
            return None
        if current_user.rol == "admin":
            return session.get("tenant_activo", None)
        elif current_user.rol == "cliente":
            return current_user.id
        elif current_user.rol == "cajero":
            return current_user.tenant_id
        return None

    @app.context_processor
    def inject_config():
        config_cliente = None
        tenant_id = get_tenant_id()
        if tenant_id:
            # La configuración del cliente se guarda en la base de datos principal
            config_cliente = ConfiguracionCliente.query.get(tenant_id)
        return dict(config_cliente=config_cliente, tenant_id=tenant_id)

    # ---------- AUTENTICACIÓN ----------
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username")
            password = request.form.get("password")
            user = Usuario.query.filter_by(username=username).first()
            if user and user.check_password(password) and user.activo:
                login_user(user)
                # Si es cliente, asegurar que su base de datos exista
                if user.rol == "cliente":
                    init_cliente_db(user.id)
                return redirect(url_for("panel"))
            flash("Usuario o contraseña incorrectos, o usuario deshabilitado.", "error")
        return render_template("login.html", config=app.config)

    @app.route("/logout")
    @login_required
    def logout():
        session.pop("tenant_activo", None)
        logout_user()
        return redirect(url_for("login"))

    # ---------- PANEL ----------
    @app.route("/panel")
    @login_required
    def panel():
        ventas_cajero = 0
        if current_user.rol == "cajero":
            db_sess = get_db_session()
            movimientos = db_sess.query(Movimiento).filter_by(tipo="venta").all()
            ventas_cajero = sum(m.monto for m in movimientos)
            db_sess.close()

        tenants = []
        if current_user.rol == "admin":
            tenants = Usuario.query.filter_by(rol="cliente", activo=True).all()

        return render_template(
            "panel.html",
            config=app.config,
            user=current_user,
            ventas_cajero=ventas_cajero,
            tenants=tenants,
            tenant_activo=session.get("tenant_activo"),
        )

    # ---------- SELECCIONAR TENANT (solo admin) ----------
    @app.route("/admin/seleccionar_tenant/<int:tenant_id>")
    @login_required
    @rol_requerido("admin")
    def seleccionar_tenant(tenant_id):
        session["tenant_activo"] = tenant_id
        flash(
            f"Ahora administrás el cliente {Usuario.query.get(tenant_id).username}.",
            "success",
        )
        return redirect(url_for("panel"))

    @app.route("/admin/limpiar_tenant")
    @login_required
    @rol_requerido("admin")
    def limpiar_tenant():
        session.pop("tenant_activo", None)
        flash("Volviste a la vista global de administrador.", "success")
        return redirect(url_for("panel"))

    # ---------- USUARIOS ----------
    @app.route("/usuarios")
    @login_required
    @rol_requerido("admin", "cliente")
    def usuarios():
        tenant_id = get_tenant_id()
        if current_user.rol == "admin" and tenant_id is None:
            lista_usuarios = Usuario.query.all()
        else:
            lista_usuarios = Usuario.query.filter_by(tenant_id=tenant_id).all()
        return render_template(
            "usuarios.html",
            config=app.config,
            user=current_user,
            usuarios=lista_usuarios,
        )

    @app.route("/usuarios/crear", methods=["GET", "POST"])
    @login_required
    @rol_requerido("admin", "cliente")
    def crear_usuario():
        if request.method == "POST":
            username = request.form.get("username")
            password = request.form.get("password")
            rol = request.form.get("rol")
            tenant_id = get_tenant_id()

            if current_user.rol == "cliente" and rol == "admin":
                flash("Un cliente no puede crear administradores del sistema.", "error")
                return redirect(url_for("crear_usuario"))

            if Usuario.query.filter_by(username=username).first():
                flash("Ese usuario ya existe.", "error")
                return redirect(url_for("crear_usuario"))

            nuevo = Usuario(username=username, rol=rol, tenant_id=tenant_id)
            nuevo.set_password(password)
            db.session.add(nuevo)
            db.session.commit()
            flash(f"Usuario {username} creado correctamente.", "success")
            return redirect(url_for("usuarios"))

        return render_template(
            "crear_usuario.html", config=app.config, user=current_user
        )

    @app.route("/clientes/configurar/<int:usuario_id>", methods=["GET", "POST"])
    @login_required
    @rol_requerido("admin")
    def configurar_cliente(usuario_id):
        usuario = Usuario.query.get_or_404(usuario_id)
        if usuario.rol != "cliente":
            flash("Solo se puede configurar usuarios con rol cliente.", "error")
            return redirect(url_for("usuarios"))

        config_cliente = ConfiguracionCliente.query.get(usuario_id)
        if not config_cliente:
            config_cliente = ConfiguracionCliente(id=usuario_id)
            db.session.add(config_cliente)
            db.session.commit()

        if request.method == "POST":
            config_cliente.nombre_app = request.form.get("nombre_app")
            config_cliente.logo = request.form.get("logo") or "logo_gufi.png"
            config_cliente.color_primario = (
                request.form.get("color_primario") or "#1e3a8a"
            )
            db.session.commit()
            flash(f"Configuración de {usuario.username} actualizada.", "success")
            return redirect(url_for("usuarios"))

        return render_template(
            "configurar_cliente.html",
            config=app.config,
            user=current_user,
            cliente=usuario,
            config_cliente=config_cliente,
        )

    # ---------- CLIENTES (los que compran) ----------
    @app.route("/clientes")
    @login_required
    @rol_requerido("admin", "cliente", "cajero")
    def clientes():
        db_sess = get_db_session()
        lista = db_sess.query(Cliente).all()
        db_sess.close()
        return render_template(
            "clientes.html", config=app.config, user=current_user, clientes=lista
        )

    @app.route("/clientes/crear", methods=["GET", "POST"])
    @login_required
    @rol_requerido("admin", "cliente")
    def crear_cliente():
        if request.method == "POST":
            nombre = request.form.get("nombre")
            apellido = request.form.get("apellido")
            cuit = request.form.get("cuit")
            direccion = request.form.get("direccion")
            empresa = request.form.get("empresa")

            db_sess = get_db_session()
            if db_sess.query(Cliente).filter_by(cuit=cuit).first():
                flash("Ya existe un cliente con ese CUIT/CUIL.", "error")
                db_sess.close()
                return redirect(url_for("crear_cliente"))

            nuevo = Cliente(
                nombre=nombre,
                apellido=apellido,
                cuit=cuit,
                direccion=direccion,
                empresa=empresa,
            )
            db_sess.add(nuevo)
            db_sess.commit()
            db_sess.close()
            flash(f"Cliente {nombre} {apellido} creado correctamente.", "success")
            return redirect(url_for("clientes"))

        return render_template(
            "crear_cliente.html", config=app.config, user=current_user
        )

    @app.route("/clientes/<int:cliente_id>")
    @login_required
    @rol_requerido("admin", "cliente", "cajero")
    def dashboard_cliente(cliente_id):
        db_sess = get_db_session()
        cliente = db_sess.query(Cliente).get(cliente_id)
        movimientos = (
            db_sess.query(Movimiento)
            .filter_by(cliente_id=cliente_id)
            .order_by(Movimiento.fecha.desc())
            .all()
        )
        db_sess.close()

        total_ventas = sum(m.monto for m in movimientos if m.tipo == "venta")
        total_devoluciones = sum(m.monto for m in movimientos if m.tipo == "devolucion")
        total_pagos = sum(m.monto for m in movimientos if m.tipo == "pago")

        return render_template(
            "dashboard_cliente.html",
            config=app.config,
            user=current_user,
            cliente=cliente,
            movimientos=movimientos,
            total_ventas=total_ventas,
            total_devoluciones=total_devoluciones,
            total_pagos=total_pagos,
        )

    # ---------- VENTAS ----------
    @app.route("/vender")
    @login_required
    @rol_requerido("admin", "cliente", "cajero")
    def vender():
        db_sess = get_db_session()
        clientes = db_sess.query(Cliente).all()
        productos = db_sess.query(Producto).filter_by(activo=True).all()
        db_sess.close()
        return render_template(
            "vender.html",
            config=app.config,
            user=current_user,
            clientes=clientes,
            productos=productos,
        )

    @app.route("/vender/registrar", methods=["POST"])
    @login_required
    @rol_requerido("admin", "cliente", "cajero")
    def registrar_venta():
        cliente_id = request.form.get("cliente_id")
        tipo = request.form.get("tipo")
        monto = float(request.form.get("monto"))
        descripcion = request.form.get("descripcion")
        pago_real = request.form.get("pago_real")

        if not cliente_id:
            flash("Tenés que seleccionar un cliente.", "error")
            return redirect(url_for("vender"))

        if pago_real:
            pago_real = float(pago_real)
            if pago_real < monto:
                flash(
                    "El pago real es menor al monto total. Revisá el vuelto.", "error"
                )
                return redirect(url_for("vender"))

        db_sess = get_db_session()
        nuevo = Movimiento(
            cliente_id=cliente_id, tipo=tipo, monto=monto, descripcion=descripcion
        )
        db_sess.add(nuevo)
        db_sess.commit()
        db_sess.close()

        if pago_real and tipo == "venta":
            vuelto = pago_real - monto
            flash(f"Venta registrada. Vuelto: $ {vuelto:.2f}", "success")
        else:
            flash("Movimiento registrado correctamente.", "success")

        return redirect(url_for("vender"))

    # ---------- PRODUCTOS ----------
    @app.route("/productos")
    @login_required
    def productos():
        db_sess = get_db_session()
        lista = db_sess.query(Producto).filter_by(activo=True).all()
        db_sess.close()
        return render_template(
            "productos.html", config=app.config, user=current_user, productos=lista
        )

    @app.route("/productos/crear", methods=["GET", "POST"])
    @login_required
    @rol_requerido("admin", "cliente")
    def crear_producto():
        if request.method == "POST":
            nombre = request.form.get("nombre")
            descripcion = request.form.get("descripcion")
            precio = float(request.form.get("precio"))
            imagen = request.form.get("imagen") or "producto_generico.png"

            db_sess = get_db_session()
            nuevo = Producto(
                nombre=nombre, descripcion=descripcion, precio=precio, imagen=imagen
            )
            db_sess.add(nuevo)
            db_sess.commit()
            db_sess.close()
            flash(f"Producto {nombre} creado correctamente.", "success")
            return redirect(url_for("productos"))

        return render_template(
            "crear_producto.html", config=app.config, user=current_user
        )

    @app.route("/productos/editar/<int:producto_id>", methods=["GET", "POST"])
    @login_required
    @rol_requerido("admin", "cliente")
    def editar_producto(producto_id):
        db_sess = get_db_session()
        producto = db_sess.query(Producto).get(producto_id)
        if request.method == "POST":
            producto.nombre = request.form.get("nombre")
            producto.descripcion = request.form.get("descripcion")
            producto.precio = float(request.form.get("precio"))
            producto.imagen = request.form.get("imagen") or "producto_generico.png"
            db_sess.commit()
            db_sess.close()
            flash("Producto actualizado correctamente.", "success")
            return redirect(url_for("productos"))
        db_sess.close()
        return render_template(
            "editar_producto.html",
            config=app.config,
            user=current_user,
            producto=producto,
        )

    @app.route("/productos/eliminar/<int:producto_id>", methods=["POST"])
    @login_required
    @rol_requerido("admin", "cliente")
    def eliminar_producto(producto_id):
        db_sess = get_db_session()
        producto = db_sess.query(Producto).get(producto_id)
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
        db_sess.close()
        flash(f"Producto {producto.nombre} eliminado y registrado.", "success")
        return redirect(url_for("productos"))

    @app.route("/productos/eliminados")
    @login_required
    @rol_requerido("admin", "cliente")
    def productos_eliminados():
        db_sess = get_db_session()
        lista = (
            db_sess.query(ProductoEliminado)
            .order_by(ProductoEliminado.fecha_eliminacion.desc())
            .all()
        )
        db_sess.close()
        return render_template(
            "productos_eliminados.html",
            config=app.config,
            user=current_user,
            eliminados=lista,
        )

    # ---------- JUEGO Y RANKING ----------
    @app.route("/juego")
    @login_required
    def juego():
        return render_template("juego.html", config=app.config, user=current_user)

    @app.route("/juego/guardar", methods=["POST"])
    @login_required
    def guardar_puntaje():
        data = request.get_json()
        puntaje = data.get("puntaje", 0)
        db_sess = get_db_session()
        nuevo = Puntaje(usuario_id=current_user.id, puntaje=puntaje)
        db_sess.add(nuevo)
        db_sess.commit()
        db_sess.close()
        return jsonify({"status": "ok", "puntaje": puntaje})

    @app.route("/juego/ranking")
    @login_required
    def ranking():
        db_sess = get_db_session()
        top = db_sess.query(Puntaje).order_by(Puntaje.puntaje.desc()).limit(10).all()
        db_sess.close()
        return render_template(
            "ranking.html", config=app.config, user=current_user, top=top
        )

    # ---------- RUTA RAÍZ ----------
    @app.route("/")
    def inicio():
        return redirect(url_for("login"))

    # ---------- CREAR TABLAS, USUARIOS POR DEFECTO Y DATOS DE PRUEBA ----------
    with app.app_context():
        # Crear la base de datos principal (autenticación y gestión de tenants)
        db.create_all()

        # Usuarios por defecto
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

        # Crear la base de datos para el usuario 'cliente' por defecto
        cliente_user = Usuario.query.filter_by(username="cliente").first()
        if cliente_user:
            init_cliente_db(cliente_user.id)

        # Cargar datos de prueba en la base de datos del cliente 'cliente'
        CARGAR_DATOS_PRUEBA = True
        if CARGAR_DATOS_PRUEBA:
            engine = create_engine(f"sqlite:///{get_cliente_db_path(cliente_user.id)}")
            Session = sessionmaker(bind=engine)
            db_sess = Session()

            if db_sess.query(Cliente).count() == 0:
                nombres = [
                    "Juan",
                    "María",
                    "Pedro",
                    "Ana",
                    "Luis",
                    "Carla",
                    "Diego",
                    "Laura",
                    "Pablo",
                    "Sofía",
                ]
                apellidos = [
                    "Pérez",
                    "Gómez",
                    "López",
                    "Martínez",
                    "Rodríguez",
                    "Fernández",
                    "Sosa",
                    "Torres",
                    "Ruiz",
                    "Díaz",
                ]
                empresas = [
                    "Pérez S.A.",
                    "Gómez Hnos.",
                    "López & Cía.",
                    "Martínez SRL",
                    "Rodríguez S.A.",
                    "Fernández Ltda.",
                    "Sosa S.A.",
                    "Torres SRL",
                    "Ruiz & Asoc.",
                    "Díaz S.A.",
                ]

                for i in range(10):
                    c = Cliente(
                        nombre=nombres[i],
                        apellido=apellidos[i],
                        cuit=f"20-{10000000 + i}-9",
                        direccion=f"Calle Falsa {100 + i}",
                        empresa=empresas[i],
                    )
                    db_sess.add(c)
                db_sess.commit()
                print(
                    "[PRUEBA] 10 clientes de prueba cargados en la base del cliente 'cliente'."
                )

                categorias = [
                    "Lápiz",
                    "Cuaderno",
                    "Goma",
                    "Regla",
                    "Marcador",
                    "Carpeta",
                    "Papel",
                    "Bolígrafo",
                    "Tijera",
                    "Cola",
                ]
                for i in range(100):
                    categoria = categorias[i % len(categorias)]
                    p = Producto(
                        nombre=f"{categoria} {i+1}",
                        descripcion=f"Producto de prueba {i+1}",
                        precio=round(random.uniform(10, 1000), 2),
                        imagen="producto_generico.png",
                    )
                    db_sess.add(p)
                db_sess.commit()
                print(
                    "[PRUEBA] 100 productos de prueba cargados en la base del cliente 'cliente'."
                )
            db_sess.close()

        # Backup automático
        try:
            from backup_automatico import iniciar_backup_automatico

            iniciar_backup_automatico()
        except Exception as e:
            print(f"[BACKUP] No se pudo iniciar el backup automático: {e}")

    return app
