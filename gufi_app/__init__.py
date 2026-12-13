from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from .models import db, Usuario, Cliente, Producto, Movimiento, Puntaje, ProductoEliminado, ConfiguracionCliente
from functools import wraps

login_manager = LoginManager()

def create_app():
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object('config.Config')

    db.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = 'login'
    login_manager.login_message = 'Tenés que iniciar sesión para entrar.'

    @login_manager.user_loader
    def load_user(user_id):
        return Usuario.query.get(int(user_id))

    def rol_requerido(*roles):
        def decorator(f):
            @wraps(f)
            def decorated_function(*args, **kwargs):
                if not current_user.is_authenticated or current_user.rol not in roles:
                    flash('No tenés permiso para acceder a esta sección.', 'error')
                    return redirect(url_for('panel'))
                return f(*args, **kwargs)
            return decorated_function
        return decorator

    @app.context_processor
    def inject_config():
        config_cliente = None
        if current_user.is_authenticated and current_user.rol == 'cliente':
            config_cliente = ConfiguracionCliente.query.filter_by(usuario_id=current_user.id).first()
        return dict(config_cliente=config_cliente)

    # ---------- AUTENTICACIÓN ----------
    @app.route('/login', methods=['GET', 'POST'])
    def login():
        if request.method == 'POST':
            username = request.form.get('username')
            password = request.form.get('password')
            user = Usuario.query.filter_by(username=username).first()
            if user and user.check_password(password) and user.activo:
                login_user(user)
                return redirect(url_for('panel'))
            flash('Usuario o contraseña incorrectos, o usuario deshabilitado.', 'error')
        return render_template('login.html', config=app.config)

    @app.route('/logout')
    @login_required
    def logout():
        logout_user()
        return redirect(url_for('login'))

    # ---------- PANEL ----------
    @app.route('/panel')
    @login_required
    def panel():
        ventas_cajero = 0
        if current_user.rol == 'cajero':
            movimientos = Movimiento.query.filter_by(tipo='venta').all()
            ventas_cajero = sum(m.monto for m in movimientos if m.cliente_id is not None)

        return render_template('panel.html', config=app.config, user=current_user,
                               ventas_cajero=ventas_cajero)

    # ---------- USUARIOS ----------
    @app.route('/usuarios')
    @login_required
    @rol_requerido('admin', 'cliente')
    def usuarios():
        lista_usuarios = Usuario.query.all()
        return render_template('usuarios.html', config=app.config, user=current_user, usuarios=lista_usuarios)

    @app.route('/usuarios/crear', methods=['GET', 'POST'])
    @login_required
    @rol_requerido('admin', 'cliente')
    def crear_usuario():
        if request.method == 'POST':
            username = request.form.get('username')
            password = request.form.get('password')
            rol = request.form.get('rol')

            if current_user.rol == 'cliente' and rol == 'admin':
                flash('Un cliente no puede crear administradores del sistema.', 'error')
                return redirect(url_for('crear_usuario'))

            if Usuario.query.filter_by(username=username).first():
                flash('Ese usuario ya existe.', 'error')
                return redirect(url_for('crear_usuario'))

            nuevo = Usuario(username=username, rol=rol)
            nuevo.set_password(password)
            db.session.add(nuevo)
            db.session.commit()
            flash(f'Usuario {username} creado correctamente.', 'success')
            return redirect(url_for('usuarios'))

        return render_template('crear_usuario.html', config=app.config, user=current_user)

    @app.route('/clientes/configurar/<int:usuario_id>', methods=['GET', 'POST'])
    @login_required
    @rol_requerido('admin')
    def configurar_cliente(usuario_id):
        usuario = Usuario.query.get_or_404(usuario_id)
        if usuario.rol != 'cliente':
            flash('Solo se puede configurar usuarios con rol cliente.', 'error')
            return redirect(url_for('usuarios'))

        config_cliente = ConfiguracionCliente.query.filter_by(usuario_id=usuario_id).first()
        if not config_cliente:
            config_cliente = ConfiguracionCliente(usuario_id=usuario_id)
            db.session.add(config_cliente)
            db.session.commit()

        if request.method == 'POST':
            config_cliente.nombre_app = request.form.get('nombre_app')
            config_cliente.logo = request.form.get('logo') or 'logo_gufi.png'
            config_cliente.color_primario = request.form.get('color_primario') or '#1e3a8a'
            db.session.commit()
            flash(f'Configuración de {usuario.username} actualizada.', 'success')
            return redirect(url_for('usuarios'))

        return render_template('configurar_cliente.html', config=app.config, user=current_user,
                               cliente=usuario, config_cliente=config_cliente)

    # ---------- CLIENTES ----------
    @app.route('/clientes')
    @login_required
    @rol_requerido('admin', 'cliente', 'cajero')
    def clientes():
        lista = Cliente.query.all()
        return render_template('clientes.html', config=app.config, user=current_user, clientes=lista)

    @app.route('/clientes/crear', methods=['GET', 'POST'])
    @login_required
    @rol_requerido('admin', 'cliente')
    def crear_cliente():
        if request.method == 'POST':
            nombre = request.form.get('nombre')
            apellido = request.form.get('apellido')
            cuit = request.form.get('cuit')
            direccion = request.form.get('direccion')
            empresa = request.form.get('empresa')

            if Cliente.query.filter_by(cuit=cuit).first():
                flash('Ya existe un cliente con ese CUIT/CUIL.', 'error')
                return redirect(url_for('crear_cliente'))

            nuevo = Cliente(nombre=nombre, apellido=apellido, cuit=cuit, direccion=direccion, empresa=empresa)
            db.session.add(nuevo)
            db.session.commit()
            flash(f'Cliente {nombre} {apellido} creado correctamente.', 'success')
            return redirect(url_for('clientes'))

        return render_template('crear_cliente.html', config=app.config, user=current_user)

    @app.route('/clientes/<int:cliente_id>')
    @login_required
    @rol_requerido('admin', 'cliente', 'cajero')
    def dashboard_cliente(cliente_id):
        cliente = Cliente.query.get_or_404(cliente_id)
        movimientos = Movimiento.query.filter_by(cliente_id=cliente_id).order_by(Movimiento.fecha.desc()).all()

        total_ventas = sum(m.monto for m in movimientos if m.tipo == 'venta')
        total_devoluciones = sum(m.monto for m in movimientos if m.tipo == 'devolucion')
        total_pagos = sum(m.monto for m in movimientos if m.tipo == 'pago')

        return render_template('dashboard_cliente.html', config=app.config, user=current_user,
                               cliente=cliente, movimientos=movimientos,
                               total_ventas=total_ventas, total_devoluciones=total_devoluciones,
                               total_pagos=total_pagos)

    # ---------- VENTAS ----------
    @app.route('/vender')
    @login_required
    @rol_requerido('admin', 'cliente', 'cajero')
    def vender():
        clientes = Cliente.query.all()
        productos = Producto.query.filter_by(activo=True).all()
        return render_template('vender.html', config=app.config, user=current_user,
                               clientes=clientes, productos=productos)

    @app.route('/vender/registrar', methods=['POST'])
    @login_required
    @rol_requerido('admin', 'cliente', 'cajero')
    def registrar_venta():
        cliente_id = request.form.get('cliente_id')
        tipo = request.form.get('tipo')
        monto = float(request.form.get('monto'))
        descripcion = request.form.get('descripcion')
        pago_real = request.form.get('pago_real')

        if not cliente_id:
            flash('Tenés que seleccionar un cliente.', 'error')
            return redirect(url_for('vender'))

        if pago_real:
            pago_real = float(pago_real)
            if pago_real < monto:
                flash('El pago real es menor al monto total. Revisá el vuelto.', 'error')
                return redirect(url_for('vender'))

        nuevo = Movimiento(cliente_id=cliente_id, tipo=tipo, monto=monto, descripcion=descripcion)
        db.session.add(nuevo)
        db.session.commit()

        if pago_real and tipo == 'venta':
            vuelto = pago_real - monto
            flash(f'Venta registrada. Vuelto: $ {vuelto:.2f}', 'success')
        else:
            flash('Movimiento registrado correctamente.', 'success')

        return redirect(url_for('vender'))

    # ---------- PRODUCTOS ----------
    @app.route('/productos')
    @login_required
    def productos():
        lista = Producto.query.filter_by(activo=True).all()
        return render_template('productos.html', config=app.config, user=current_user, productos=lista)

    @app.route('/productos/crear', methods=['GET', 'POST'])
    @login_required
    @rol_requerido('admin', 'cliente')
    def crear_producto():
        if request.method == 'POST':
            nombre = request.form.get('nombre')
            descripcion = request.form.get('descripcion')
            precio = float(request.form.get('precio'))
            imagen = request.form.get('imagen') or 'producto_generico.png'

            nuevo = Producto(nombre=nombre, descripcion=descripcion, precio=precio, imagen=imagen)
            db.session.add(nuevo)
            db.session.commit()
            flash(f'Producto {nombre} creado correctamente.', 'success')
            return redirect(url_for('productos'))

        return render_template('crear_producto.html', config=app.config, user=current_user)

    @app.route('/productos/editar/<int:producto_id>', methods=['GET', 'POST'])
    @login_required
    @rol_requerido('admin', 'cliente')
    def editar_producto(producto_id):
        producto = Producto.query.get_or_404(producto_id)
        if request.method == 'POST':
            producto.nombre = request.form.get('nombre')
            producto.descripcion = request.form.get('descripcion')
            producto.precio = float(request.form.get('precio'))
            producto.imagen = request.form.get('imagen') or 'producto_generico.png'
            db.session.commit()
            flash('Producto actualizado correctamente.', 'success')
            return redirect(url_for('productos'))
        return render_template('editar_producto.html', config=app.config, user=current_user, producto=producto)

    @app.route('/productos/eliminar/<int:producto_id>', methods=['POST'])
    @login_required
    @rol_requerido('admin', 'cliente')
    def eliminar_producto(producto_id):
        producto = Producto.query.get_or_404(producto_id)
        registro = ProductoEliminado(
            producto_id=producto.id,
            nombre=producto.nombre,
            descripcion=producto.descripcion,
            precio=producto.precio,
            imagen=producto.imagen,
            eliminado_por_id=current_user.id
        )
        db.session.add(registro)
        producto.activo = False
        db.session.commit()
        flash(f'Producto {producto.nombre} eliminado y registrado.', 'success')
        return redirect(url_for('productos'))

    @app.route('/productos/eliminados')
    @login_required
    @rol_requerido('admin', 'cliente')
    def productos_eliminados():
        lista = ProductoEliminado.query.order_by(ProductoEliminado.fecha_eliminacion.desc()).all()
        return render_template('productos_eliminados.html', config=app.config, user=current_user, eliminados=lista)

    # ---------- JUEGO Y RANKING ----------
    @app.route('/juego')
    @login_required
    def juego():
        return render_template('juego.html', config=app.config, user=current_user)

    @app.route('/juego/guardar', methods=['POST'])
    @login_required
    def guardar_puntaje():
        data = request.get_json()
        puntaje = data.get('puntaje', 0)
        nuevo = Puntaje(usuario_id=current_user.id, puntaje=puntaje)
        db.session.add(nuevo)
        db.session.commit()
        return jsonify({'status': 'ok', 'puntaje': puntaje})

    @app.route('/juego/ranking')
    @login_required
    def ranking():
        top = Puntaje.query.order_by(Puntaje.puntaje.desc()).limit(10).all()
        return render_template('ranking.html', config=app.config, user=current_user, top=top)

    # ---------- RUTA RAÍZ ----------
    @app.route('/')
    def inicio():
        return redirect(url_for('login'))

    # ---------- CREAR TABLAS Y ADMIN POR DEFECTO ----------
    with app.app_context():
        db.create_all()
        if not Usuario.query.filter_by(username='admin').first():
            admin = Usuario(username='admin', rol='admin')
            admin.set_password('admin123')
            db.session.add(admin)
            db.session.commit()
            print('Usuario admin creado con contraseña admin123')

    return app