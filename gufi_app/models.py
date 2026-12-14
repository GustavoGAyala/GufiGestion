from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, timezone
from sqlalchemy import CheckConstraint, Index, UniqueConstraint, text

db = SQLAlchemy()


def utcnow_naive():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Usuario(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    rol = db.Column(db.String(20), nullable=False, default="cajero")
    plan = db.Column(
        db.String(20), nullable=False, default="inventario", server_default="inventario"
    )
    activo = db.Column(db.Boolean, default=True)
    tenant_id = db.Column(
        db.Integer, nullable=True
    )  # ID del cliente (dueño) al que pertenece

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Cliente(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False)
    apellido = db.Column(db.String(100), nullable=False)
    cuit = db.Column(db.String(20), unique=True, nullable=False)
    direccion = db.Column(db.String(200), nullable=True)
    empresa = db.Column(db.String(100), nullable=True)
    fecha_alta = db.Column(db.DateTime, default=utcnow_naive)


class Producto(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False)
    descripcion = db.Column(db.String(300), nullable=True)
    precio = db.Column(db.Float, nullable=False)
    imagen = db.Column(db.String(200), nullable=True, default="producto_generico.png")
    activo = db.Column(db.Boolean, default=True)


class Almacen(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False)
    descripcion = db.Column(db.String(300), nullable=True)
    creado_en = db.Column(db.DateTime, default=utcnow_naive, nullable=False)

    productos = db.relationship(
        "ProductoAlmacen", back_populates="almacen", cascade="all, delete-orphan"
    )


class ProductoAlmacen(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    almacen_id = db.Column(
        db.Integer, db.ForeignKey("almacen.id", ondelete="CASCADE"), nullable=False
    )
    producto_id = db.Column(
        db.Integer, db.ForeignKey("producto.id", ondelete="CASCADE"), nullable=False
    )
    cantidad = db.Column(db.Integer, nullable=False, default=0)

    __table_args__ = (
        db.UniqueConstraint("almacen_id", "producto_id", name="uq_almacen_producto"),
    )

    almacen = db.relationship("Almacen", back_populates="productos")
    producto = db.relationship("Producto")


class ProductoEliminado(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    producto_id = db.Column(db.Integer, nullable=False)
    nombre = db.Column(db.String(100), nullable=False)
    descripcion = db.Column(db.String(300), nullable=True)
    precio = db.Column(db.Float, nullable=False)
    imagen = db.Column(db.String(200), nullable=True)
    eliminado_por_id = db.Column(
        db.Integer, db.ForeignKey("usuario.id"), nullable=False
    )
    fecha_eliminacion = db.Column(db.DateTime, default=utcnow_naive)

    eliminado_por = db.relationship(
        "Usuario",
        foreign_keys=[eliminado_por_id],
        backref=db.backref("productos_eliminados", lazy=True),
    )


class Movimiento(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    cliente_id = db.Column(db.Integer, db.ForeignKey("cliente.id"), nullable=False)
    tipo = db.Column(db.String(20), nullable=False)
    monto = db.Column(db.Float, nullable=False)
    descripcion = db.Column(db.String(200), nullable=True)
    fecha = db.Column(db.DateTime, default=utcnow_naive)

    cliente = db.relationship("Cliente", backref=db.backref("movimientos", lazy=True))


class Caja(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    cajero_id = db.Column(db.Integer, nullable=False)
    cajero_username = db.Column(db.String(50), nullable=False)
    monto_inicial = db.Column(db.Float, nullable=False)
    abierta_en = db.Column(db.DateTime, default=utcnow_naive, nullable=False)
    cerrada_en = db.Column(db.DateTime, nullable=True)
    efectivo_contado = db.Column(db.Float, nullable=True)
    diferencia = db.Column(db.Float, nullable=True)
    cerrada_por_id = db.Column(db.Integer, nullable=True)
    cerrada_por_username = db.Column(db.String(50), nullable=True)

    __table_args__ = (
        Index(
            "uq_caja_abierta_por_cajero",
            "cajero_id",
            unique=True,
            sqlite_where=text("cerrada_en IS NULL"),
        ),
    )

    ventas = db.relationship("VentaPOS", back_populates="caja")


class VentaPOS(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    caja_id = db.Column(db.Integer, db.ForeignKey("caja.id"), nullable=False)
    cliente_id = db.Column(db.Integer, db.ForeignKey("cliente.id"), nullable=False)
    cajero_id = db.Column(db.Integer, nullable=False)
    cajero_username = db.Column(db.String(50), nullable=False)
    subtotal = db.Column(db.Float, nullable=False)
    iva_porcentaje = db.Column(db.Float, nullable=False, default=21)
    iva = db.Column(db.Float, nullable=False)
    total = db.Column(db.Float, nullable=False)
    efectivo_entregado = db.Column(db.Float, nullable=False, default=0)
    cambio = db.Column(db.Float, nullable=False, default=0)
    creada_en = db.Column(db.DateTime, default=utcnow_naive, nullable=False)

    caja = db.relationship("Caja", back_populates="ventas")
    cliente = db.relationship("Cliente")
    items = db.relationship(
        "ItemVentaPOS", back_populates="venta", cascade="all, delete-orphan"
    )
    pagos = db.relationship(
        "PagoVentaPOS", back_populates="venta", cascade="all, delete-orphan"
    )


class ItemVentaPOS(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    venta_id = db.Column(
        db.Integer, db.ForeignKey("venta_pos.id", ondelete="CASCADE"), nullable=False
    )
    producto_id = db.Column(db.Integer, db.ForeignKey("producto.id"), nullable=False)
    almacen_id = db.Column(db.Integer, db.ForeignKey("almacen.id"), nullable=False)
    producto_nombre = db.Column(db.String(100), nullable=False)
    cantidad = db.Column(db.Integer, nullable=False)
    precio_unitario = db.Column(db.Float, nullable=False)
    subtotal = db.Column(db.Float, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "venta_id",
            "almacen_id",
            "producto_id",
            name="uq_venta_pos_producto_almacen",
        ),
        CheckConstraint("cantidad > 0", name="ck_item_venta_pos_cantidad_positiva"),
    )

    venta = db.relationship("VentaPOS", back_populates="items")
    producto = db.relationship("Producto")
    almacen = db.relationship("Almacen")


class PagoVentaPOS(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    venta_id = db.Column(
        db.Integer, db.ForeignKey("venta_pos.id", ondelete="CASCADE"), nullable=False
    )
    medio = db.Column(db.String(20), nullable=False)
    monto = db.Column(db.Float, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "medio IN ('efectivo', 'debito')", name="ck_pago_venta_pos_medio"
        ),
    )

    venta = db.relationship("VentaPOS", back_populates="pagos")


class Puntaje(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey("usuario.id"), nullable=False)
    puntaje = db.Column(db.Integer, nullable=False, default=0)
    fecha = db.Column(db.DateTime, default=utcnow_naive)

    usuario = db.relationship(
        "Usuario", foreign_keys=[usuario_id], backref=db.backref("puntajes", lazy=True)
    )


class ConfiguracionCliente(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre_app = db.Column(db.String(100), nullable=False, default="GufiGestion")
    logo = db.Column(db.String(200), nullable=False, default="Logo_gufi.png")
    color_primario = db.Column(db.String(20), nullable=False, default="#1e3a8a")
