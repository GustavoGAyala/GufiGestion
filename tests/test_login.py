import sqlite3

import pytest

from gufi_app import create_app
from gufi_app.models import Usuario, db


@pytest.fixture
def app():
    return create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-key",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "PLAN_CLIENTE": "pro",
        }
    )


@pytest.fixture
def client(app):
    with app.app_context():
        usuario = Usuario(username="test", rol="admin")
        usuario.set_password("clave-segura")
        db.session.add(usuario)
        db.session.commit()

    return app.test_client()


def test_raiz_muestra_login(client):
    response = client.get("/", follow_redirects=True)

    assert response.status_code == 200
    assert b"Ingresar" in response.data


def test_login_correcto_abre_panel_existente(client):
    response = client.post(
        "/login",
        data={"username": "test", "password": "clave-segura"},
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert "Estadísticas globales" in response.get_data(as_text=True)
    assert b"Gestionar productos" in response.data


def test_login_incorrecto_muestra_error(client):
    response = client.post(
        "/login",
        data={"username": "test", "password": "incorrecta"},
    )

    assert response.status_code == 200
    assert (
        "Usuario o contraseña incorrectos, o usuario deshabilitado.".encode()
        in response.data
    )
    assert b'role="alertdialog"' in response.data
    assert b">OK</button>" in response.data


@pytest.mark.parametrize(
    "path",
    ["/usuarios", "/clientes", "/productos", "/juego", "/juego/ranking"],
)
def test_rutas_del_panel_renderizan(client, path):
    client.post(
        "/login",
        data={"username": "test", "password": "clave-segura"},
    )

    response = client.get(path)

    assert response.status_code == 200


def test_ruta_vender_antigua_redirige_al_punto_de_venta(client):
    client.post(
        "/login",
        data={"username": "test", "password": "clave-segura"},
    )

    response = client.get("/vender")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/punto-de-venta")


def test_dashboard_inventario_renderiza_en_plan_pro(client, monkeypatch):
    from gufi_app import db
    import gufi_app.inventario.routes as inventario_routes

    with client.application.app_context():
        tenant = Usuario(username="negocio", rol="cliente", plan="inventario")
        tenant.set_password("clave-segura")
        db.session.add(tenant)
        db.session.commit()
        tenant_id = tenant.id

    monkeypatch.setattr(inventario_routes, "get_db_session", lambda: db.session)
    client.post(
        "/login",
        data={"username": "test", "password": "clave-segura"},
    )
    client.get(f"/admin/seleccionar_tenant/{tenant_id}")

    response = client.get("/inventario/")

    assert response.status_code == 200
    assert b"Almacenes" in response.data
    assert b"/static/Logo_gufi.png" in response.data


def test_login_basico_abre_panel_core():
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-key",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "PLAN_CLIENTE": "basico",
        }
    )

    with app.app_context():
        usuario = Usuario(username="test", rol="admin")
        usuario.set_password("clave-segura")
        db.session.add(usuario)
        db.session.commit()

    response = app.test_client().post(
        "/login",
        data={"username": "test", "password": "clave-segura"},
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert "Estadísticas globales" in response.get_data(as_text=True)
    assert b"Abrir inventario" not in response.data


def test_migracion_asigna_plan_a_usuarios_existentes(tmp_path):
    database_path = tmp_path / "legacy.db"
    connection = sqlite3.connect(database_path)
    connection.execute(
        "CREATE TABLE usuario ("
        "id INTEGER PRIMARY KEY, username VARCHAR(50) NOT NULL UNIQUE, "
        "password_hash VARCHAR(200) NOT NULL, rol VARCHAR(20) NOT NULL, "
        "activo BOOLEAN, tenant_id INTEGER)"
    )
    connection.execute(
        "INSERT INTO usuario "
        "(username, password_hash, rol, activo, tenant_id) "
        "VALUES (?, ?, ?, ?, ?)",
        ("cliente-antiguo", "hash", "cliente", 1, None),
    )
    connection.commit()
    connection.close()

    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-key",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database_path}",
            "PLAN_CLIENTE": "basico",
        }
    )

    with app.app_context():
        usuario = Usuario.query.filter_by(username="cliente-antiguo").one()
        assert usuario.plan == "core"
