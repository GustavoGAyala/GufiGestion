from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from .models import Almacen, Cliente, Producto, ProductoAlmacen


_CLIENTES_DEMO = (
    ("Juan", "Pérez", "Pérez S.A."),
    ("María", "Gómez", "Gómez Hnos."),
    ("Pedro", "López", "López & Cía."),
    ("Ana", "Martínez", "Martínez SRL"),
    ("Luis", "Rodríguez", "Rodríguez S.A."),
    ("Carla", "Fernández", "Fernández Ltda."),
    ("Diego", "Sosa", "Sosa S.A."),
    ("Laura", "Torres", "Torres SRL"),
    ("Pablo", "Ruiz", "Ruiz & Asoc."),
    ("Sofía", "Díaz", "Díaz S.A."),
)
_CATEGORIAS_DEMO = (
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
)


def cargar_datos_demo(db_sess):
    for index, (nombre, apellido, empresa) in enumerate(_CLIENTES_DEMO):
        cuit = f"20-{10000000 + index}-9"
        if db_sess.query(Cliente).filter_by(cuit=cuit).first() is None:
            db_sess.add(
                Cliente(
                    nombre=nombre,
                    apellido=apellido,
                    cuit=cuit,
                    direccion=f"Calle Falsa {100 + index}",
                    empresa=empresa,
                )
            )

    almacen = db_sess.query(Almacen).filter_by(nombre="Almacén Demo").first()
    if almacen is None:
        almacen = Almacen(
            nombre="Almacén Demo",
            descripcion="Almacén creado junto con los datos de demostración.",
        )
        db_sess.add(almacen)
        db_sess.flush()

    for index in range(100):
        numero = index + 1
        descripcion = f"Producto de prueba {numero}"
        producto = db_sess.query(Producto).filter_by(descripcion=descripcion).first()
        if producto is None:
            categoria = _CATEGORIAS_DEMO[index % len(_CATEGORIAS_DEMO)]
            producto = Producto(
                nombre=f"{categoria} {numero}",
                descripcion=descripcion,
                precio=round(10 + ((index * 97) % 991), 2),
                imagen=f"{numero:03}.jpg",
            )
            db_sess.add(producto)
            db_sess.flush()
        else:
            producto.imagen = f"{numero:03}.jpg"

        asignacion = (
            db_sess.query(ProductoAlmacen)
            .filter_by(almacen_id=almacen.id, producto_id=producto.id)
            .first()
        )
        if asignacion is None:
            db_sess.add(
                ProductoAlmacen(
                    almacen_id=almacen.id,
                    producto_id=producto.id,
                    cantidad=10 + index,
                )
            )

    db_sess.commit()


def cargar_datos_demo_cliente(tenant_id):
    from .core.routes import get_cliente_db_path, init_cliente_db

    init_cliente_db(tenant_id)
    engine = create_engine(f"sqlite:///{get_cliente_db_path(tenant_id)}")
    session_factory = sessionmaker(bind=engine)
    try:
        with session_factory() as db_sess:
            cargar_datos_demo(db_sess)
    finally:
        engine.dispose()
