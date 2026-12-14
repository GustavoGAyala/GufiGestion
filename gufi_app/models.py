from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime

db = SQLAlchemy()


class Usuario(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    rol = db.Column(db.String(20), nullable=False, default="cajero")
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
    fecha_alta = db.Column(db.DateTime, default=datetime.utcnow)


class Producto(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False)
    descripcion = db.Column(db.String(300), nullable=True)
    precio = db.Column(db.Float, nullable=False)
    imagen = db.Column(db.String(200), nullable=True, default="producto_generico.png")
    activo = db.Column(db.Boolean, default=True)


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
    fecha_eliminacion = db.Column(db.DateTime, default=datetime.utcnow)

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
    fecha = db.Column(db.DateTime, default=datetime.utcnow)

    cliente = db.relationship("Cliente", backref=db.backref("movimientos", lazy=True))


class Puntaje(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey("usuario.id"), nullable=False)
    puntaje = db.Column(db.Integer, nullable=False, default=0)
    fecha = db.Column(db.DateTime, default=datetime.utcnow)

    usuario = db.relationship(
        "Usuario", foreign_keys=[usuario_id], backref=db.backref("puntajes", lazy=True)
    )


class ConfiguracionCliente(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre_app = db.Column(db.String(100), nullable=False, default="GufiGestion")
    logo = db.Column(db.String(200), nullable=False, default="logo_gufi.png")
    color_primario = db.Column(db.String(20), nullable=False, default="#1e3a8a")
