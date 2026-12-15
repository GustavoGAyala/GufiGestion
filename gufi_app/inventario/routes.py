import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import joinedload

from ..core.routes import get_db_session, get_plan_actual, get_tenant_id, rol_requerido
from ..models import Almacen, Producto, ProductoAlmacen
from ..product_images import ProductImageError, remove_product_image, save_product_image
from ..user_avatars import AVATAR_LABELS, DEFAULT_USER_AVATAR, WAREHOUSE_AVATARS


inventario_bp = Blueprint("inventario", __name__)
LIMITE_ALMACENES_INVENTARIO = 2


@inventario_bp.before_request
def validar_acceso_inventario():
    if not current_user.is_authenticated:
        return None
    if get_plan_actual() != "inventario":
        flash("La sección Inventario requiere el plan Inventario.", "error")
        return redirect(url_for("core.panel"))
    if current_user.rol == "admin" and get_tenant_id() is None:
        flash("Seleccioná un negocio para abrir el Inventario.", "error")
        return redirect(url_for("core.panel"))
    return None


@inventario_bp.route("/")
@login_required
def dashboard():
    db_sess = get_db_session()
    try:
        almacenes = (
            db_sess.query(Almacen, func.count(ProductoAlmacen.id))
            .outerjoin(ProductoAlmacen, ProductoAlmacen.almacen_id == Almacen.id)
            .group_by(Almacen.id)
            .order_by(Almacen.nombre)
            .all()
        )
    finally:
        db_sess.close()
    return render_template(
        "inventario/dashboard.html",
        almacenes=almacenes,
        limite_almacenes=LIMITE_ALMACENES_INVENTARIO,
    )


@inventario_bp.route("/almacenes/nuevo", methods=["GET", "POST"])
@login_required
@rol_requerido("admin", "cliente", "administrador", permiso="puede_gestionar_stock")
def crear_almacen():
    if request.method == "POST":
        nombre = request.form.get("nombre", "").strip()
        descripcion = request.form.get("descripcion", "").strip()
        avatar = request.form.get("avatar", DEFAULT_USER_AVATAR)
        color = request.form.get("color", "#1e3a8a").strip()
        if not nombre:
            flash("Ingresá un nombre para el almacén.", "error")
            return redirect(url_for("inventario.crear_almacen"))
        if avatar not in WAREHOUSE_AVATARS:
            flash("Seleccioná uno de los avatares disponibles.", "error")
            return redirect(url_for("inventario.crear_almacen"))
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            flash("Seleccioná un color válido para el almacén.", "error")
            return redirect(url_for("inventario.crear_almacen"))

        db_sess = get_db_session()
        try:
            if db_sess.query(Almacen).count() >= LIMITE_ALMACENES_INVENTARIO:
                flash(
                    "El plan Inventario permite hasta "
                    f"{LIMITE_ALMACENES_INVENTARIO} almacenes.",
                    "error",
                )
                return redirect(url_for("inventario.dashboard"))
            existente = (
                db_sess.query(Almacen)
                .filter(func.lower(Almacen.nombre) == nombre.lower())
                .first()
            )
            if existente:
                flash("Ya existe un almacén con ese nombre.", "error")
                return redirect(url_for("inventario.crear_almacen"))
            almacen = Almacen(
                nombre=nombre,
                descripcion=descripcion or None,
                avatar=avatar,
                color=color.lower(),
            )
            db_sess.add(almacen)
            db_sess.commit()
        finally:
            db_sess.close()

        flash("Almacén creado correctamente.", "success")
        return redirect(url_for("inventario.dashboard"))

    db_sess = get_db_session()
    try:
        limite_alcanzado = db_sess.query(Almacen).count() >= LIMITE_ALMACENES_INVENTARIO
    finally:
        db_sess.close()
    if limite_alcanzado:
        flash(
            "El plan Inventario permite hasta "
            f"{LIMITE_ALMACENES_INVENTARIO} almacenes.",
            "error",
        )
        return redirect(url_for("inventario.dashboard"))
    return render_template(
        "inventario/crear_almacen.html",
        avatares=WAREHOUSE_AVATARS,
        nombres_avatares=AVATAR_LABELS,
        avatar_predeterminado=DEFAULT_USER_AVATAR,
    )


@inventario_bp.route("/almacenes/<int:almacen_id>")
@login_required
def detalle_almacen(almacen_id):
    db_sess = get_db_session()
    try:
        almacen = db_sess.get(Almacen, almacen_id)
        if almacen is None:
            abort(404)

        productos = (
            db_sess.query(ProductoAlmacen)
            .options(joinedload(ProductoAlmacen.producto))
            .filter_by(almacen_id=almacen_id)
            .join(Producto)
            .order_by(Producto.nombre)
            .all()
        )
        ids_asignados = {item.producto_id for item in productos}
        disponibles = (
            db_sess.query(Producto)
            .filter_by(activo=True)
            .order_by(Producto.nombre)
            .all()
        )
        disponibles = [
            producto for producto in disponibles if producto.id not in ids_asignados
        ]
    finally:
        db_sess.close()

    return render_template(
        "inventario/almacen.html",
        almacen=almacen,
        productos=productos,
        productos_disponibles=disponibles,
    )


@inventario_bp.route("/almacenes/<int:almacen_id>/productos/agregar", methods=["POST"])
@login_required
@rol_requerido("admin", "cliente", "administrador", permiso="puede_gestionar_stock")
def agregar_producto(almacen_id):
    try:
        producto_id = int(request.form.get("producto_id", ""))
        cantidad = int(request.form.get("cantidad", "0"))
    except ValueError:
        flash("Seleccioná un producto e ingresá una cantidad válida.", "error")
        return redirect(url_for("inventario.detalle_almacen", almacen_id=almacen_id))

    if cantidad < 0:
        flash("La cantidad no puede ser negativa.", "error")
        return redirect(url_for("inventario.detalle_almacen", almacen_id=almacen_id))

    db_sess = get_db_session()
    try:
        almacen = db_sess.get(Almacen, almacen_id)
        producto = db_sess.get(Producto, producto_id)
        if almacen is None or producto is None or not producto.activo:
            abort(404)
        asignacion = (
            db_sess.query(ProductoAlmacen)
            .filter_by(almacen_id=almacen_id, producto_id=producto_id)
            .first()
        )
        if asignacion:
            flash("Ese producto ya está en este almacén.", "error")
            return redirect(
                url_for("inventario.detalle_almacen", almacen_id=almacen_id)
            )
        db_sess.add(
            ProductoAlmacen(
                almacen_id=almacen_id, producto_id=producto_id, cantidad=cantidad
            )
        )
        db_sess.commit()
    finally:
        db_sess.close()

    flash("Producto agregado al almacén.", "success")
    return redirect(url_for("inventario.detalle_almacen", almacen_id=almacen_id))


@inventario_bp.route("/almacenes/<int:almacen_id>/productos/nuevo", methods=["POST"])
@login_required
@rol_requerido(
    "admin",
    "cliente",
    "administrador",
    permiso=("puede_crear_productos", "puede_gestionar_stock"),
)
def crear_producto_en_almacen(almacen_id):
    nombre = request.form.get("nombre", "").strip()
    descripcion = request.form.get("descripcion", "").strip()

    try:
        precio = Decimal(request.form.get("precio", "").replace(",", "."))
        cantidad = int(request.form.get("cantidad", "0"))
    except (InvalidOperation, ValueError):
        flash("Ingresá un precio y una cantidad válidos.", "error")
        return redirect(url_for("inventario.detalle_almacen", almacen_id=almacen_id))

    if not nombre or not precio.is_finite() or precio < 0 or cantidad < 0:
        flash("Revisá el nombre, precio y cantidad del producto.", "error")
        return redirect(url_for("inventario.detalle_almacen", almacen_id=almacen_id))

    verificacion_sesion = get_db_session()
    try:
        if verificacion_sesion.get(Almacen, almacen_id) is None:
            abort(404)
    finally:
        verificacion_sesion.close()

    try:
        imagen_cargada = save_product_image(request.files.get("imagen_archivo"))
    except ProductImageError as error:
        flash(str(error), "error")
        return redirect(url_for("inventario.detalle_almacen", almacen_id=almacen_id))
    imagen_guardada = imagen_cargada[1] if imagen_cargada else None
    imagen = imagen_cargada[0] if imagen_cargada else "producto_generico.png"

    db_sess = get_db_session()
    try:
        producto = Producto(
            nombre=nombre,
            descripcion=descripcion or None,
            precio=float(precio.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            imagen=imagen,
        )
        db_sess.add(producto)
        db_sess.flush()
        db_sess.add(
            ProductoAlmacen(
                almacen_id=almacen_id, producto_id=producto.id, cantidad=cantidad
            )
        )
        db_sess.commit()
    except SQLAlchemyError:
        db_sess.rollback()
        remove_product_image(imagen_guardada)
        raise
    finally:
        db_sess.close()

    flash("Producto creado y agregado al almacén.", "success")
    return redirect(url_for("inventario.detalle_almacen", almacen_id=almacen_id))


@inventario_bp.route(
    "/almacenes/<int:almacen_id>/productos/<int:producto_id>/cantidad",
    methods=["POST"],
)
@login_required
@rol_requerido("admin", "cliente", "administrador", permiso="puede_gestionar_stock")
def actualizar_cantidad(almacen_id, producto_id):
    try:
        cantidad = int(request.form.get("cantidad", ""))
    except ValueError:
        flash("Ingresá una cantidad válida.", "error")
        return redirect(url_for("inventario.detalle_almacen", almacen_id=almacen_id))
    if cantidad < 0:
        flash("La cantidad no puede ser negativa.", "error")
        return redirect(url_for("inventario.detalle_almacen", almacen_id=almacen_id))

    db_sess = get_db_session()
    try:
        asignacion = (
            db_sess.query(ProductoAlmacen)
            .filter_by(almacen_id=almacen_id, producto_id=producto_id)
            .first()
        )
        if asignacion is None:
            abort(404)
        asignacion.cantidad = cantidad
        db_sess.commit()
    finally:
        db_sess.close()

    flash("Stock actualizado.", "success")
    return redirect(url_for("inventario.detalle_almacen", almacen_id=almacen_id))


@inventario_bp.route(
    "/almacenes/<int:almacen_id>/productos/<int:producto_id>/quitar",
    methods=["POST"],
)
@login_required
@rol_requerido("admin", "cliente", "administrador", permiso="puede_gestionar_stock")
def quitar_producto(almacen_id, producto_id):
    db_sess = get_db_session()
    try:
        asignacion = (
            db_sess.query(ProductoAlmacen)
            .filter_by(almacen_id=almacen_id, producto_id=producto_id)
            .first()
        )
        if asignacion is None:
            abort(404)
        db_sess.delete(asignacion)
        db_sess.commit()
    finally:
        db_sess.close()

    flash("Producto quitado del almacén.", "success")
    return redirect(url_for("inventario.detalle_almacen", almacen_id=almacen_id))


@inventario_bp.route("/stock")
@login_required
def stock():
    db_sess = get_db_session()
    try:
        productos = (
            db_sess.query(ProductoAlmacen)
            .options(
                joinedload(ProductoAlmacen.producto),
                joinedload(ProductoAlmacen.almacen),
            )
            .order_by(ProductoAlmacen.almacen_id)
            .all()
        )
    finally:
        db_sess.close()
    return render_template("inventario/stock.html", productos=productos)


@inventario_bp.route("/proveedores")
@login_required
def proveedores():
    return render_template("inventario/page.html", titulo="Proveedores")
