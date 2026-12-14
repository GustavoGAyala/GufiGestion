from gufi_app import create_app
from gufi_app.demo_data import cargar_datos_demo
from gufi_app.models import Almacen, Cliente, Producto, ProductoAlmacen, db


def test_datos_demo_son_completos_idempotentes_y_tienen_imagenes_numeradas():
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-key",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "PLAN_CLIENTE": "pro",
        }
    )

    with app.app_context():
        cargar_datos_demo(db.session)
        cargar_datos_demo(db.session)

        assert db.session.query(Cliente).count() == 10
        assert db.session.query(Producto).count() == 100
        assert db.session.query(Almacen).count() == 1
        assert db.session.query(ProductoAlmacen).count() == 100
        assert {imagen for (imagen,) in db.session.query(Producto.imagen).all()} == {
            f"{numero:03}.jpg" for numero in range(1, 101)
        }


def test_foto_demo_ausente_usa_el_logo_hasta_que_se_agregue():
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-key",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "PLAN_CLIENTE": "pro",
        }
    )

    with app.test_request_context():
        image_url = app.jinja_env.globals["static_image_url"]

        assert image_url("001.jpg") == "/static/Logo_gufi.png"
        assert image_url("cliente.png") == "/static/cliente.png"
