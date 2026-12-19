import json
from datetime import timedelta
from io import BytesIO
from pathlib import Path

import pytest
import qrcode
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from gufi_app import create_app
from gufi_app.models import (
    Almacen,
    Caja,
    Cliente,
    ConfiguracionCliente,
    ItemVentaPOS,
    Movimiento,
    PagoVentaPOS,
    Producto,
    ProductoAlmacen,
    Puntaje,
    Usuario,
    VentaPOS,
    db,
    utcnow_naive,
)


def ingresar_como_cliente(client, monkeypatch):
    import gufi_app.core.routes as core_routes

    monkeypatch.setattr(core_routes, "get_db_session", lambda: db.session)
    monkeypatch.setattr(core_routes, "init_cliente_db", lambda tenant_id: None)
    client.get("/logout")
    response = client.post(
        "/login",
        data={"username": "cliente-test", "password": "clave-segura"},
    )
    assert response.status_code == 302


@pytest.fixture
def authenticated_client(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-key",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "PLAN_CLIENTE": "pro",
        }
    )
    app.static_folder = str(tmp_path / "static")

    with app.app_context():
        admin = Usuario(username="admin-test", rol="admin")
        admin.set_password("clave-segura")
        tenant = Usuario(username="cliente-test", rol="cliente")
        tenant.set_password("clave-segura")
        cliente = Cliente(
            nombre="Ana",
            apellido="Prueba",
            cuit="20999999991",
        )
        producto = Producto(nombre="Producto test", precio=100)
        producto_disponible = Producto(nombre="Producto libre", precio=80)
        producto_segundo = Producto(nombre="Segundo producto", precio=50)
        almacen = Almacen(nombre="Principal", descripcion="Almacén de prueba")
        db.session.add_all(
            [
                admin,
                tenant,
                cliente,
                producto,
                producto_disponible,
                producto_segundo,
                almacen,
            ]
        )
        db.session.flush()
        db.session.add(
            ProductoAlmacen(almacen_id=almacen.id, producto_id=producto.id, cantidad=4)
        )
        db.session.add(
            ProductoAlmacen(
                almacen_id=almacen.id,
                producto_id=producto_segundo.id,
                cantidad=10,
            )
        )
        db.session.add(Puntaje(usuario_id=admin.id, puntaje=500))
        db.session.commit()
        ids = {
            "tenant": tenant.id,
            "cliente": cliente.id,
            "producto": producto.id,
            "producto_disponible": producto_disponible.id,
            "producto_segundo": producto_segundo.id,
            "almacen": almacen.id,
        }

    client = app.test_client()
    response = client.post(
        "/login",
        data={"username": "admin-test", "password": "clave-segura"},
    )
    assert response.status_code == 302
    return client, ids


def test_todas_las_rutas_get_de_core_e_inventario(
    authenticated_client, monkeypatch, tmp_path
):
    client, ids = authenticated_client
    import gufi_app.core.routes as core_routes

    tenant_folder = tmp_path / "tenant_dbs"
    tenant_folder.mkdir()
    monkeypatch.setattr(core_routes, "DB_FOLDER", str(tenant_folder))
    tenant_engine = create_engine(
        f"sqlite:///{core_routes.get_cliente_db_path(ids['tenant'])}"
    )
    db.metadata.create_all(tenant_engine)
    tenant_session = sessionmaker(bind=tenant_engine)()
    tenant_session.add(Almacen(id=ids["almacen"], nombre="Principal"))
    tenant_session.commit()
    tenant_session.close()
    tenant_engine.dispose()
    rutas_con_tabla = {
        "/usuarios",
        "/clientes",
        f"/clientes/{ids['cliente']}",
        "/productos",
        "/productos/eliminados",
        "/juego/ranking",
    }
    paths = {
        "/": 302,
        "/login": 302,
        "/panel": 200,
        f"/admin/seleccionar_tenant/{ids['tenant']}": 302,
        "/admin/limpiar_tenant": 302,
        "/usuarios": 200,
        "/usuarios/crear": 200,
        f"/clientes/configurar/{ids['tenant']}": 200,
        "/clientes": 200,
        "/clientes/crear": 200,
        f"/clientes/{ids['cliente']}": 200,
        "/vender": 302,
        "/cajas": 302,
        "/estadisticas": 200,
        "/punto-de-venta": 302,
        "/productos": 200,
        "/productos/crear": 200,
        f"/productos/editar/{ids['producto']}": 200,
        "/productos/eliminados": 200,
        "/juego": 200,
        "/juego/ranking": 200,
        "/inventario/": 200,
        "/inventario/stock": 200,
        "/inventario/proveedores": 200,
        "/inventario/almacenes/nuevo": 200,
        f"/inventario/almacenes/{ids['almacen']}": 200,
        "/logout": 302,
    }

    for path, expected_status in paths.items():
        if path.startswith("/inventario"):
            client.get(f"/admin/seleccionar_tenant/{ids['tenant']}")
        response = client.get(path)
        assert response.status_code == expected_status, (
            f"{path} devolvió {response.status_code}: "
            f"{response.get_data(as_text=True)[:300]}"
        )
        if path == "/panel":
            assert b"Estad\xc3\xadsticas globales" in response.data
            assert b"Estad\xc3\xadsticas de este negocio" not in response.data
            assert b'id="selector-cliente"' in response.data
            assert b"Volver al Home" in response.data
            assert b'id="mobile-menu-toggle"' in response.data
            assert b'id="panel-sidebar"' in response.data
            assert b'class="menu-game-link"' in response.data
            assert b"Jugar un recreo retro" not in response.data
            assert b"Ver ranking del juego" not in response.data
        if path == f"/clientes/{ids['cliente']}":
            assert b'name="viewport"' in response.data
            assert b'class="total-box total-ventas"' in response.data
            assert b'class="tabla-contenedor"' in response.data
        if path in rutas_con_tabla:
            if path == "/productos":
                assert b'id="buscar-productos"' in response.data
                assert b'id="pagina-siguiente"' in response.data
                assert f"/productos/{ids['producto']}/qr".encode() in response.data
                assert b"data-qr-toggle" in response.data
                assert b"Generar QR" in response.data
                assert b'<img class="codigo-qr" src=' not in response.data
            else:
                assert b"data-table-search" in response.data, path
        if path == "/juego":
            assert b'href="/juego/ranking"' in response.data
        if path == "/juego/ranking":
            assert b"<main>" in response.data
            assert b"gufi-menu-fijo" not in response.data


def test_ficha_publica_y_codigo_qr_de_producto(authenticated_client, monkeypatch):
    client, ids = authenticated_client
    import gufi_app.core.routes as core_routes

    with client.application.test_request_context("/", base_url="http://127.0.0.1:5000"):
        assert core_routes._url_producto_publico_qr(ids["producto"], ids["tenant"]) == (
            f"http://192.168.100.2:5000/producto/{ids['producto']}"
            f"?tenant_id={ids['tenant']}"
        )
        monkeypatch.setitem(
            client.application.config,
            "QR_PUBLIC_BASE_URL",
            "https://gufi.example.com",
        )
        assert core_routes._url_producto_publico_qr(ids["producto"], ids["tenant"]) == (
            f"https://gufi.example.com/producto/{ids['producto']}"
            f"?tenant_id={ids['tenant']}"
        )

    client.get("/logout")

    ficha = client.get(f"/producto/{ids['producto']}")
    assert ficha.status_code == 200
    assert b"Producto test" in ficha.data
    assert b"$ 100,00" in ficha.data

    inicio = client.post(
        "/login",
        data={"username": "admin-test", "password": "clave-segura"},
    )
    assert inicio.status_code == 302
    codigo = client.get(f"/productos/{ids['producto']}/qr")
    assert codigo.status_code == 200
    assert codigo.mimetype == "image/svg+xml"
    assert b"<svg" in codigo.data


def test_qr_de_cliente_carga_producto_en_el_punto_de_venta(
    authenticated_client, monkeypatch, tmp_path
):
    client, ids = authenticated_client
    import gufi_app.core.routes as core_routes

    tenant_folder = tmp_path / "tenant_qr"
    tenant_folder.mkdir()
    monkeypatch.setattr(core_routes, "DB_FOLDER", str(tenant_folder))
    tenant_engine = create_engine(
        f"sqlite:///{core_routes.get_cliente_db_path(ids['tenant'])}"
    )
    db.metadata.create_all(tenant_engine)
    tenant_session = sessionmaker(bind=tenant_engine)()
    tenant_session.add(
        Producto(
            id=77,
            nombre="Producto con QR",
            descripcion="Detalle público",
            precio=275,
        )
    )
    tenant_session.add(Almacen(id=ids["almacen"], nombre="QR deposito"))
    tenant_session.flush()
    tenant_session.add(
        ProductoAlmacen(
            almacen_id=ids["almacen"],
            producto_id=77,
            cantidad=10,
        )
    )
    tenant_session.commit()
    tenant_session.close()
    tenant_engine.dispose()

    qr_url = f"/producto/77?tenant_id={ids['tenant']}"
    ficha_qr_legacy = client.get(f"/producto/77?tenat_id={ids['tenant']}")
    assert ficha_qr_legacy.status_code == 200
    assert b"Producto con QR" in ficha_qr_legacy.data

    response = client.get(qr_url)
    assert response.status_code == 200
    assert b"Producto con QR" in response.data
    assert b"Seleccionar este negocio para vender" in response.data

    response = client.get(
        f"/admin/seleccionar_tenant/{ids['tenant']}?next=producto&producto_id=77"
    )
    assert response.status_code == 302
    assert response.location.endswith(f"/producto/77?tenant_id={ids['tenant']}")

    response = client.get(response.location)
    assert response.status_code == 200
    assert b"Abrir o seleccionar una caja para agregar" in response.data

    response = client.post(f"/producto/77/agregar?tenant_id={ids['tenant']}")
    assert response.status_code == 302
    assert response.location.endswith("/cajas")
    with client.session_transaction() as session_data:
        assert session_data["producto_qr_pendiente"] == {
            "producto_id": 77,
            "tenant_id": ids["tenant"],
        }

    response = client.post(
        "/cajas/abrir",
        data={
            "cajero_id": ids["tenant"],
            "cajero_password": "clave-segura",
            "monto_inicial": "1000",
        },
    )
    assert response.status_code == 302
    punto_de_venta = client.get(response.location)
    assert punto_de_venta.status_code == 200
    assert b"const productoEscaneado = 77;" in punto_de_venta.data
    assert f"const almacenEscaneado = {ids['almacen']};".encode() in punto_de_venta.data
    assert b'id="escanearProducto"' in punto_de_venta.data
    boton_escanear = punto_de_venta.data.split(b'id="escanearProducto"', 1)[1].split(
        b">", 1
    )[0]
    assert b"disabled" not in boton_escanear
    assert b"BarcodeDetector" in punto_de_venta.data
    codigo_png = BytesIO()
    qrcode.make(
        f"http://192.168.100.2:5000/producto/77?tenant_id={ids['tenant']}"
    ).save(codigo_png, format="PNG")
    codigo_png.seek(0)
    respuesta_qr = client.post(
        "/punto-de-venta/qr/decodificar",
        data={"imagen": (codigo_png, "producto.png")},
        content_type="multipart/form-data",
    )
    assert respuesta_qr.status_code == 200
    assert respuesta_qr.json["value"].endswith(
        f"/producto/77?tenant_id={ids['tenant']}"
    )
    ficha_con_caja = client.get(qr_url)
    assert ficha_con_caja.status_code == 200
    assert b"Agregar al punto de venta" in ficha_con_caja.data
    response = client.post(f"/producto/77/agregar?tenant_id={ids['tenant']}")
    assert response.status_code == 302
    assert response.location.endswith("/punto-de-venta?producto_id=77")

    client.get("/logout")
    ficha = client.get(qr_url)
    assert ficha.status_code == 200
    assert b"Producto con QR" in ficha.data
    assert b"Detalle p\xc3\xbablico" in ficha.data


def test_ranking_muestra_puntajes_y_nombres(authenticated_client):
    client, _ = authenticated_client

    response = client.get("/juego/ranking")

    assert response.status_code == 200
    assert b"admin-test" in response.data
    assert b"500" in response.data
    assert b"gufi-menu-fijo" not in response.data


def test_venta_de_producto_descuenta_stock_y_rechaza_stock_insuficiente(
    authenticated_client, monkeypatch
):
    client, ids = authenticated_client
    ingresar_como_cliente(client, monkeypatch)

    response = client.post(
        "/cajas/abrir",
        data={
            "cajero_id": ids["tenant"],
            "cajero_password": "clave-segura",
            "monto_inicial": "1000",
        },
    )
    assert response.status_code == 302
    caja_abierta = client.get("/cajas")
    assert caja_abierta.status_code == 200
    assert b"$ 1.000,00" in caja_abierta.data

    response = client.get("/punto-de-venta")
    assert response.status_code == 200
    assert b"IVA 21%" in response.data
    assert b'class="gufi-menu-fijo"' not in response.data
    html_pos = response.get_data(as_text=True)
    assert 'id="productoIdInput"' in html_pos
    assert 'id="buscarProductoInput"' not in html_pos
    assert 'id="productoSelect"' in html_pos
    contenido_principal = html_pos.split("<main>", 1)[1].split("</main>", 1)[0]
    assert 'id="formAutorizacion"' in contenido_principal
    assert 'id="escanearProducto"' in contenido_principal
    assert 'id="qrScannerDialog"' in contenido_principal
    assert 'id="qrScannerVideo"' in contenido_principal

    items = [
        {
            "producto_id": ids["producto"],
            "almacen_id": ids["almacen"],
            "cantidad": 2,
        },
        {
            "producto_id": ids["producto_segundo"],
            "almacen_id": ids["almacen"],
            "cantidad": 1,
        },
    ]

    response = client.post(
        "/punto-de-venta/registrar",
        data={
            "cliente_id": ids["cliente"],
            "items_json": json.dumps(items),
            "efectivo_entregado": "100",
            "debito": "100",
        },
        follow_redirects=True,
    )
    assert b"debe cubrir el total" in response.data
    with client.application.app_context():
        assert db.session.query(VentaPOS).count() == 0
        assert (
            db.session.query(ProductoAlmacen)
            .filter_by(almacen_id=ids["almacen"], producto_id=ids["producto"])
            .one()
            .cantidad
            == 4
        )

    response = client.post(
        "/punto-de-venta/registrar",
        data={
            "cliente_id": ids["cliente"],
            "items_json": json.dumps(items),
            "efectivo_entregado": "220",
            "debito": "100",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Cambio: $ 17,50" in response.data
    assert b"Efectivo esperado en caja: $ 1.202,50" in response.data

    with client.application.app_context():
        venta = db.session.query(VentaPOS).one()
        assert venta.subtotal == 250
        assert venta.iva == 52.5
        assert venta.total == 302.5
        assert venta.cambio == 17.5
        assert db.session.query(ItemVentaPOS).filter_by(venta_id=venta.id).count() == 2
        pagos = {
            pago.medio: pago.monto
            for pago in db.session.query(PagoVentaPOS).filter_by(venta_id=venta.id)
        }
        assert pagos == {"efectivo": 202.5, "debito": 100}
        assert (
            db.session.query(ProductoAlmacen)
            .filter_by(almacen_id=ids["almacen"], producto_id=ids["producto"])
            .one()
            .cantidad
            == 2
        )
        assert (
            db.session.query(ProductoAlmacen)
            .filter_by(
                almacen_id=ids["almacen"],
                producto_id=ids["producto_segundo"],
            )
            .one()
            .cantidad
            == 9
        )
        caja = db.session.query(Caja).one()
        caja_id = caja.id

    response = client.post(
        f"/cajas/{caja_id}/cerrar",
        data={"efectivo_contado": "1200"},
        follow_redirects=True,
    )
    assert b"Diferencia de efectivo: -$ 2,50" in response.data
    with client.application.app_context():
        caja = db.session.get(Caja, caja_id)
        assert caja.cerrada_en is not None
        assert caja.efectivo_contado == 1200
        assert caja.diferencia == -2.5
    assert client.get("/punto-de-venta").status_code == 302


def test_cajero_creado_con_tenant_y_credenciales_puede_abrir_caja(
    authenticated_client, monkeypatch
):
    client, ids = authenticated_client
    import gufi_app.core.routes as core_routes

    monkeypatch.setattr(core_routes, "get_db_session", lambda: db.session)
    monkeypatch.setattr(core_routes, "init_cliente_db", lambda tenant_id: None)
    client.get(f"/admin/seleccionar_tenant/{ids['tenant']}")
    response = client.post(
        "/usuarios/crear",
        data={
            "username": "cajero-nuevo",
            "password": "clave-cajero",
            "rol": "cajero",
        },
    )
    assert response.status_code == 302

    with client.application.app_context():
        cajero = Usuario.query.filter_by(username="cajero-nuevo").one()
        assert cajero.tenant_id == ids["tenant"]
        assert cajero.check_password("clave-cajero")

    cajas_response = client.get("/cajas")
    assert cajas_response.status_code == 200
    assert b'name="cajero_id"' in cajas_response.data
    assert b'name="cajero_password"' in cajas_response.data
    response = client.post(
        "/cajas/abrir",
        data={
            "cajero_id": cajero.id,
            "cajero_password": "incorrecta",
            "monto_inicial": "300",
        },
        follow_redirects=True,
    )
    assert b"Cajero o contrase\xc3\xb1a incorrectos" in response.data
    assert b'role="alertdialog"' in response.data
    assert b">OK</button>" in response.data

    response = client.post(
        "/cajas/abrir",
        data={
            "cajero_id": cajero.id,
            "cajero_password": "clave-cajero",
            "monto_inicial": "300",
        },
    )
    assert response.status_code == 302
    with client.application.app_context():
        assert (
            db.session.query(Caja).filter_by(cajero_id=cajero.id, cerrada_en=None).one()
        )
    response = client.get("/punto-de-venta")
    assert response.status_code == 200
    assert b"Cajero: cajero-nuevo" in response.data
    assert b'name="cajero_id"' in client.get("/cajas").data
    response = client.post(
        "/punto-de-venta/registrar",
        data={
            "cliente_id": ids["cliente"],
            "items_json": json.dumps(
                [
                    {
                        "producto_id": ids["producto"],
                        "almacen_id": ids["almacen"],
                        "cantidad": 1,
                    }
                ]
            ),
            "efectivo_entregado": "121",
            "debito": "0",
        },
    )
    assert response.status_code == 302
    with client.application.app_context():
        venta = db.session.query(VentaPOS).one()
        assert venta.cajero_id == cajero.id
        assert venta.cajero_username == "cajero-nuevo"

    response = client.post(
        "/cajas/abrir",
        data={
            "cajero_id": ids["tenant"],
            "cajero_password": "clave-segura",
            "monto_inicial": "400",
        },
    )
    assert response.status_code == 302
    with client.application.app_context():
        caja_owner_id = (
            db.session.query(Caja)
            .filter_by(cajero_id=ids["tenant"], cerrada_en=None)
            .one()
            .id
        )

    client.get("/logout")
    response = client.post(
        "/login",
        data={"username": "cajero-nuevo", "password": "clave-cajero"},
    )
    assert response.status_code == 302
    assert client.get("/cajas").status_code == 200
    response = client.post(
        "/cajas/abrir",
        data={
            "cajero_id": cajero.id,
            "cajero_password": "clave-cajero",
            "monto_inicial": "500",
        },
    )
    assert response.status_code == 302
    assert client.get("/punto-de-venta").status_code == 200
    response = client.post(
        "/cajas/abrir",
        data={
            "cajero_id": cajero.id,
            "cajero_password": "clave-cajero",
            "monto_inicial": "600",
        },
        follow_redirects=True,
    )
    assert b"Ese cajero ya tiene una caja abierta" in response.data
    assert b'role="alertdialog"' in response.data
    assert b">OK</button>" in response.data
    assert (
        client.post(
            f"/cajas/{caja_owner_id}/cerrar",
            data={"efectivo_contado": "300"},
        ).status_code
        == 403
    )
    with client.application.app_context():
        assert db.session.query(Caja).filter_by(cerrada_en=None).count() == 2


def test_crear_producto_acepta_foto_local_en_core_y_en_almacen(
    authenticated_client, monkeypatch
):
    client, ids = authenticated_client

    response = client.post(
        "/productos/crear",
        data={
            "nombre": "Foto desde core",
            "precio": "1234.56",
            "imagen_archivo": (BytesIO(b"foto core"), "foto.png"),
        },
        content_type="multipart/form-data",
    )
    assert response.status_code == 302

    import gufi_app.inventario.routes as inventario_routes

    monkeypatch.setattr(inventario_routes, "get_db_session", lambda: db.session)
    client.get(f"/admin/seleccionar_tenant/{ids['tenant']}")
    response = client.post(
        f"/inventario/almacenes/{ids['almacen']}/productos/nuevo",
        data={
            "nombre": "Foto desde almacén",
            "precio": "25.50",
            "cantidad": "3",
            "imagen_archivo": (BytesIO(b"foto almacen"), "foto.jpg"),
        },
        content_type="multipart/form-data",
    )
    assert response.status_code == 302

    upload_folder = Path(client.application.static_folder) / "uploads" / "products"
    assert len(list(upload_folder.iterdir())) == 2
    assert sorted(path.suffix for path in upload_folder.iterdir()) == [".jpg", ".png"]

    response = client.post(
        "/productos/crear",
        data={
            "nombre": "Foto inválida",
            "precio": "10",
            "imagen_archivo": (BytesIO(b"no se guarda"), "archivo.gif"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert "Elegí una imagen JPG, PNG o WEBP." in response.get_data(as_text=True)
    assert len(list(upload_folder.iterdir())) == 2


def test_formato_de_moneda_argentina(authenticated_client):
    client, _ = authenticated_client

    with client.application.app_context():
        formato = client.application.jinja_env.filters["ars"]

    assert formato(1234.56) == "$ 1.234,56"


def test_pos_y_cajas_usan_la_marca_configurada_del_cliente(
    authenticated_client, monkeypatch
):
    client, ids = authenticated_client
    import gufi_app.core.routes as core_routes

    monkeypatch.setattr(core_routes, "get_db_session", lambda: db.session)
    monkeypatch.setattr(core_routes, "init_cliente_db", lambda tenant_id: None)
    logo_path = Path(client.application.static_folder) / "marca-cliente.png"
    logo_path.parent.mkdir(parents=True, exist_ok=True)
    logo_path.write_bytes(b"logo de prueba")

    with client.application.app_context():
        db.session.add(
            ConfiguracionCliente(
                id=ids["tenant"],
                nombre_app="Negocio del cliente",
                logo="marca-cliente.png",
            )
        )
        db.session.add(
            Caja(
                cajero_id=ids["tenant"],
                cajero_username="cliente-test",
                monto_inicial=100,
            )
        )
        db.session.commit()

    ingresar_como_cliente(client, monkeypatch)

    for path in ("/cajas", "/punto-de-venta"):
        response = client.get(path)
        assert response.status_code == 200
        assert b"Negocio del cliente" in response.data
        assert b"/static/marca-cliente.png" in response.data
        assert b"Logo_gufi.png" not in response.data


def test_cliente_ve_sus_cajas_y_ventas_mientras_admin_ve_todas(
    authenticated_client, monkeypatch
):
    client, ids = authenticated_client
    import gufi_app.core.routes as core_routes

    monkeypatch.setattr(core_routes, "get_db_session", lambda: db.session)
    monkeypatch.setattr(core_routes, "init_cliente_db", lambda tenant_id: None)
    with client.application.app_context():
        admin = Usuario.query.filter_by(username="admin-test").one()
        cajero = Usuario(
            username="cajero-cliente", rol="cajero", tenant_id=ids["tenant"]
        )
        cajero.set_password("clave-cajero")
        db.session.add(cajero)
        db.session.flush()

        caja_admin = Caja(
            cajero_id=admin.id,
            cajero_username=admin.username,
            monto_inicial=500,
        )
        caja_cliente = Caja(
            cajero_id=ids["tenant"],
            cajero_username="cliente-test",
            monto_inicial=100,
        )
        caja_cajero = Caja(
            cajero_id=cajero.id,
            cajero_username=cajero.username,
            monto_inicial=200,
        )
        db.session.add_all([caja_admin, caja_cliente, caja_cajero])
        db.session.flush()

        venta_admin = VentaPOS(
            caja_id=caja_admin.id,
            cliente_id=ids["cliente"],
            cajero_id=admin.id,
            cajero_username=admin.username,
            subtotal=100,
            iva_porcentaje=21,
            iva=21,
            total=121,
        )
        venta_cajero = VentaPOS(
            caja_id=caja_cajero.id,
            cliente_id=ids["cliente"],
            cajero_id=cajero.id,
            cajero_username=cajero.username,
            subtotal=50,
            iva_porcentaje=21,
            iva=10.5,
            total=60.5,
        )
        db.session.add_all([venta_admin, venta_cajero])
        caja_admin_id = caja_admin.id
        caja_cliente_id = caja_cliente.id
        db.session.flush()
        db.session.add_all(
            [
                Movimiento(
                    cliente_id=ids["cliente"],
                    tipo="venta",
                    monto=121,
                    descripcion=f"Venta POS #{venta_admin.id}: venta admin",
                ),
                Movimiento(
                    cliente_id=ids["cliente"],
                    tipo="venta",
                    monto=60.5,
                    descripcion=f"Venta POS #{venta_cajero.id}: venta cajero",
                ),
            ]
        )
        db.session.commit()

    ingresar_como_cliente(client, monkeypatch)
    cajas_cliente = client.get("/cajas")
    assert cajas_cliente.status_code == 200
    assert b"cliente-test" in cajas_cliente.data
    assert b"cajero-cliente" in cajas_cliente.data
    assert b"admin-test" not in cajas_cliente.data

    punto_venta_cliente = client.get("/punto-de-venta")
    assert punto_venta_cliente.status_code == 200
    assert f"Caja #{caja_cliente_id}".encode() in punto_venta_cliente.data
    assert f"Caja #{caja_admin_id}".encode() not in punto_venta_cliente.data

    ventas_cliente = client.get(f"/clientes/{ids['cliente']}")
    assert ventas_cliente.status_code == 200
    assert b"venta cajero" in ventas_cliente.data
    assert b"venta admin" not in ventas_cliente.data

    client.get("/logout")
    client.post(
        "/login",
        data={"username": "admin-test", "password": "clave-segura"},
    )
    client.get(f"/admin/seleccionar_tenant/{ids['tenant']}")
    cajas_admin = client.get("/cajas")
    assert cajas_admin.status_code == 200
    assert b"admin-test" in cajas_admin.data
    assert b"cliente-test" in cajas_admin.data
    assert b"cajero-cliente" in cajas_admin.data

    ventas_admin = client.get(f"/clientes/{ids['cliente']}")
    assert b"venta admin" in ventas_admin.data
    assert b"venta cajero" in ventas_admin.data


def test_clientes_usan_bases_de_datos_independientes(
    authenticated_client, tmp_path, monkeypatch
):
    client, ids = authenticated_client
    import gufi_app.core.routes as core_routes

    tenant_folder = tmp_path / "tenants"
    monkeypatch.setattr(core_routes, "DB_FOLDER", str(tenant_folder))
    tenant_folder.mkdir()
    with client.application.app_context():
        otro_tenant = Usuario(username="otro-cliente", rol="cliente")
        otro_tenant.set_password("clave-otro")
        db.session.add(otro_tenant)
        db.session.commit()
        tenant_ids = [
            (ids["tenant"], "Negocio uno", "Producto uno", "Caja uno"),
            (otro_tenant.id, "Negocio dos", "Producto dos", "Caja dos"),
        ]

    for tenant_id, negocio, nombre_producto, nombre_caja in tenant_ids:
        core_routes.init_cliente_db(tenant_id)
        engine = create_engine(
            f"sqlite:///{core_routes.get_cliente_db_path(tenant_id)}"
        )
        db.metadata.create_all(engine)
        with sessionmaker(bind=engine)() as tenant_db:
            cliente = Cliente(
                nombre=negocio,
                apellido="Prueba",
                cuit=f"209{tenant_id:08d}",
            )
            almacen = Almacen(nombre=negocio)
            producto = Producto(nombre=nombre_producto, precio=100)
            tenant_db.add_all([cliente, almacen, producto])
            tenant_db.flush()
            tenant_db.add_all(
                [
                    ProductoAlmacen(
                        almacen_id=almacen.id,
                        producto_id=producto.id,
                        cantidad=5,
                    ),
                    Caja(
                        cajero_id=tenant_id,
                        cajero_username=nombre_caja,
                        monto_inicial=100,
                    ),
                ]
            )
            tenant_db.commit()
        engine.dispose()

    cuentas = [
        ("cliente-test", "clave-segura", "Negocio uno", "Producto uno", "Caja uno"),
        ("otro-cliente", "clave-otro", "Negocio dos", "Producto dos", "Caja dos"),
    ]
    for username, password, negocio, producto, caja in cuentas:
        client.get("/logout")
        response = client.post(
            "/login", data={"username": username, "password": password}
        )
        assert response.status_code == 302
        response = client.get("/cajas")
        assert response.status_code == 200
        assert caja.encode() in response.data
        otro_nombre_caja = "Caja dos" if caja == "Caja uno" else "Caja uno"
        assert otro_nombre_caja.encode() not in response.data

        response = client.get("/punto-de-venta")
        assert response.status_code == 200
        assert negocio.encode() in response.data
        assert producto.encode() in response.data
        otro_nombre_producto = (
            "Producto dos" if producto == "Producto uno" else "Producto uno"
        )
        assert otro_nombre_producto.encode() not in response.data


def test_estadisticas_diarias_y_ranking_por_cajero(authenticated_client, monkeypatch):
    client, ids = authenticated_client
    import gufi_app.core.routes as core_routes

    monkeypatch.setattr(core_routes, "get_db_session", lambda: db.session)
    monkeypatch.setattr(core_routes, "init_cliente_db", lambda tenant_id: None)
    with client.application.app_context():
        cajero_a = Usuario(
            username="cajero-ventas",
            rol="cajero",
            tenant_id=ids["tenant"],
        )
        cajero_a.set_password("clave-a")
        cajero_b = Usuario(
            username="cajero-unidades",
            rol="cajero",
            tenant_id=ids["tenant"],
        )
        cajero_b.set_password("clave-b")
        db.session.add_all([cajero_a, cajero_b])
        db.session.flush()

        caja_a = Caja(
            cajero_id=cajero_a.id,
            cajero_username=cajero_a.username,
            monto_inicial=100,
            cerrada_en=utcnow_naive(),
            diferencia=10,
            efectivo_contado=110,
        )
        caja_b = Caja(
            cajero_id=cajero_b.id,
            cajero_username=cajero_b.username,
            monto_inicial=100,
            cerrada_en=utcnow_naive(),
            diferencia=-2,
            efectivo_contado=98,
        )
        db.session.add_all([caja_a, caja_b])
        db.session.flush()

        venta_a = VentaPOS(
            caja_id=caja_a.id,
            cliente_id=ids["cliente"],
            cajero_id=cajero_a.id,
            cajero_username=cajero_a.username,
            subtotal=300,
            iva_porcentaje=21,
            iva=63,
            total=363,
        )
        venta_b = VentaPOS(
            caja_id=caja_b.id,
            cliente_id=ids["cliente"],
            cajero_id=cajero_b.id,
            cajero_username=cajero_b.username,
            subtotal=200,
            iva_porcentaje=21,
            iva=42,
            total=242,
        )
        db.session.add_all([venta_a, venta_b])
        db.session.flush()
        cajero_a_id = cajero_a.id
        dia_venta_a = (venta_a.creada_en + timedelta(hours=3)).date().isoformat()
        db.session.add_all(
            [
                ItemVentaPOS(
                    venta_id=venta_a.id,
                    producto_id=ids["producto"],
                    almacen_id=ids["almacen"],
                    producto_nombre="Producto test",
                    cantidad=4,
                    precio_unitario=75,
                    subtotal=300,
                ),
                ItemVentaPOS(
                    venta_id=venta_b.id,
                    producto_id=ids["producto_segundo"],
                    almacen_id=ids["almacen"],
                    producto_nombre="Segundo producto",
                    cantidad=6,
                    precio_unitario=200 / 6,
                    subtotal=200,
                ),
            ]
        )
        db.session.commit()

    ingresar_como_cliente(client, monkeypatch)
    response = client.get(f"/estadisticas?cajero_id={cajero_a_id}&dia={dia_venta_a}")
    assert response.status_code == 200
    assert b"cajero-ventas" in response.data
    assert b"$ 363,00" in response.data
    assert b"ventasChart" in response.data
    assert b"Diferencia neta" in response.data
    html = response.get_data(as_text=True)
    operaciones = html.split('id="operaciones-del-dia"', 1)[1].split("</section>", 1)[0]
    assert "Producto test" in operaciones
    assert "Venta #" in operaciones
    assert "cajero-unidades" not in operaciones
    assert "Flujo de trabajo del día" in html
    assert "Cobro pendiente" in html
    assert b"Mejores resultados del negocio" not in response.data

    response = client.get(f"/estadisticas?cajero_id={cajero_a_id}")
    assert response.status_code == 200
    fecha_visible = f"{dia_venta_a[8:10]}/{dia_venta_a[5:7]}/{dia_venta_a[:4]}"
    assert f"Operaciones del día · {fecha_visible}" in response.get_data(as_text=True)

    client.get("/logout")
    client.post(
        "/login",
        data={"username": "admin-test", "password": "clave-segura"},
    )
    client.get(f"/admin/seleccionar_tenant/{ids['tenant']}")
    response = client.get("/estadisticas")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    ventas_ranking = html.split("Mayores ventas", 1)[1].split("</article>", 1)[0]
    unidades_ranking = html.split("Más productos vendidos", 1)[1].split(
        "</article>", 1
    )[0]
    diferencias_ranking = html.split("Menor diferencia de caja", 1)[1].split(
        "</article>", 1
    )[0]
    assert "cajero-ventas" in ventas_ranking
    assert "cajero-unidades" in unidades_ranking
    assert "cajero-unidades" in diferencias_ranking

    client.get("/logout")
    client.post(
        "/login",
        data={"username": "cajero-ventas", "password": "clave-a"},
    )
    response = client.get("/estadisticas")
    assert response.status_code == 200
    assert b"Operaciones del d\xc3\xada" not in response.data
    assert b"Flujo de trabajo del d\xc3\xada" not in response.data


def test_admin_ve_estadisticas_globales_de_todos_los_negocios(
    authenticated_client, monkeypatch, tmp_path
):
    client, _ = authenticated_client
    import gufi_app.core.routes as core_routes

    tenant_folder = tmp_path / "tenant_dbs"
    tenant_folder.mkdir()
    monkeypatch.setattr(core_routes, "DB_FOLDER", str(tenant_folder))

    with client.application.app_context():
        negocios = [
            Usuario(username="negocio-global-a", rol="cliente"),
            Usuario(username="negocio-global-b", rol="cliente"),
        ]
        for negocio in negocios:
            negocio.set_password("clave-segura")
        db.session.add_all(negocios)
        db.session.flush()
        cajeros = [
            Usuario(
                username="cajero-global-ventas",
                rol="cajero",
                tenant_id=negocios[0].id,
            ),
            Usuario(
                username="cajero-global-unidades",
                rol="cajero",
                tenant_id=negocios[1].id,
            ),
        ]
        for cajero in cajeros:
            cajero.set_password("clave-segura")
        db.session.add_all(cajeros)
        db.session.commit()
        negocio_datos = [
            (negocios[0].id, cajeros[0].id, "cajero-global-ventas", 500, 2, 5),
            (negocios[1].id, cajeros[1].id, "cajero-global-unidades", 300, 8, 1),
        ]

        for (
            tenant_id,
            cajero_id,
            username,
            total,
            unidades,
            diferencia,
        ) in negocio_datos:
            engine = create_engine(
                f"sqlite:///{core_routes.get_cliente_db_path(tenant_id)}"
            )
            db.metadata.create_all(engine)
            tenant_session = sessionmaker(bind=engine)()
            try:
                cliente = Cliente(
                    nombre="Cliente",
                    apellido="Demo",
                    cuit=f"20999999{tenant_id:03d}",
                )
                producto = Producto(nombre="Producto", precio=100)
                almacen = Almacen(nombre="Principal")
                tenant_session.add_all([cliente, producto, almacen])
                tenant_session.flush()
                caja = Caja(
                    cajero_id=cajero_id,
                    cajero_username=username,
                    monto_inicial=100,
                    cerrada_en=utcnow_naive(),
                    diferencia=diferencia,
                    efectivo_contado=100 + diferencia,
                )
                tenant_session.add(caja)
                tenant_session.flush()
                venta = VentaPOS(
                    caja_id=caja.id,
                    cliente_id=cliente.id,
                    cajero_id=cajero_id,
                    cajero_username=username,
                    subtotal=total / 1.21,
                    iva_porcentaje=21,
                    iva=total - total / 1.21,
                    total=total,
                )
                tenant_session.add(venta)
                tenant_session.flush()
                tenant_session.add(
                    ItemVentaPOS(
                        venta_id=venta.id,
                        producto_id=producto.id,
                        almacen_id=almacen.id,
                        producto_nombre="Producto",
                        cantidad=unidades,
                        precio_unitario=100,
                        subtotal=total,
                    )
                )
                tenant_session.commit()
            finally:
                tenant_session.close()
                engine.dispose()

    response = client.get("/estadisticas")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    ventas_ranking = html.split("Mayores ventas", 1)[1].split("</article>", 1)[0]
    unidades_ranking = html.split("Más productos vendidos", 1)[1].split(
        "</article>", 1
    )[0]
    diferencias_ranking = html.split("Menor diferencia de caja", 1)[1].split(
        "</article>", 1
    )[0]
    assert "cajero-global-ventas" in ventas_ranking
    assert "cajero-global-unidades" in unidades_ranking
    assert "cajero-global-unidades" in diferencias_ranking
    assert "negocio-global-a" in html
    assert "negocio-global-b" in html
    assert "Ver día a día" in html


def test_panel_separa_estadisticas_por_rol(authenticated_client, monkeypatch):
    client, ids = authenticated_client
    import gufi_app.core.routes as core_routes

    monkeypatch.setattr(core_routes, "get_db_session", lambda: db.session)
    monkeypatch.setattr(core_routes, "init_cliente_db", lambda tenant_id: None)
    with client.application.app_context():
        cajeros = [
            Usuario(username="panel-cajero-a", rol="cajero", tenant_id=ids["tenant"]),
            Usuario(username="panel-cajero-b", rol="cajero", tenant_id=ids["tenant"]),
        ]
        for cajero in cajeros:
            cajero.set_password("clave-segura")
        db.session.add_all(cajeros)
        db.session.flush()
        for cajero, total, unidades, diferencia in zip(
            cajeros, (363, 242), (4, 6), (5, -2)
        ):
            caja = Caja(
                cajero_id=cajero.id,
                cajero_username=cajero.username,
                monto_inicial=100,
                cerrada_en=utcnow_naive(),
                diferencia=diferencia,
                efectivo_contado=100 + diferencia,
            )
            db.session.add(caja)
            db.session.flush()
            venta = VentaPOS(
                caja_id=caja.id,
                cliente_id=ids["cliente"],
                cajero_id=cajero.id,
                cajero_username=cajero.username,
                subtotal=total / 1.21,
                iva_porcentaje=21,
                iva=total - total / 1.21,
                total=total,
            )
            db.session.add(venta)
            db.session.flush()
            db.session.add(
                ItemVentaPOS(
                    venta_id=venta.id,
                    producto_id=ids["producto"],
                    almacen_id=ids["almacen"],
                    producto_nombre="Producto test",
                    cantidad=unidades,
                    precio_unitario=100,
                    subtotal=total,
                )
            )
        db.session.commit()

    ingresar_como_cliente(client, monkeypatch)
    response = client.get("/panel")
    assert response.status_code == 200
    html_cliente = response.get_data(as_text=True)
    assert "Estadísticas de tu negocio" in html_cliente
    assert "panel-cajero-a" in html_cliente
    assert "panel-cajero-b" in html_cliente
    assert "$ 605,00" in html_cliente
    assert 'id="dashboard-cashier"' in html_cliente
    assert 'id="dashboard-chart"' in html_cliente
    assert 'data-cashier-row="0"' in html_cliente
    assert 'data-cashier-row="1"' in html_cliente
    assert 'id="dashboard-operation-rows"' in html_cliente
    json_cajeros = html_cliente.split(
        'id="dashboard-cashier-data" type="application/json">', 1
    )[1].split("</script>", 1)[0]
    datos_cajeros = json.loads(json_cajeros)
    operaciones = [
        operacion for cajero in datos_cajeros for operacion in cajero["operaciones"]
    ]
    assert len(operaciones) == 2
    assert {operacion["total"] for operacion in operaciones} == {363.0, 242.0}
    assert all(operacion["fecha"] and operacion["hora"] for operacion in operaciones)
    tabla_operaciones = html_cliente.split('id="dashboard-operation-rows">', 1)[
        1
    ].split("</tbody>", 1)[0]
    assert tabla_operaciones.count('data-operation-row="') == 2
    assert "Venta #" in tabla_operaciones
    assert "En Operaciones, cada barra representa una venta" in html_cliente
    assert "panel-dashboard.js" in html_cliente
    assert "panel-navigation.js" in html_cliente

    client.get("/logout")
    response = client.post(
        "/login",
        data={"username": "panel-cajero-a", "password": "clave-segura"},
    )
    assert response.status_code == 302
    response = client.get("/panel")
    assert response.status_code == 200
    html_cajero = response.get_data(as_text=True)
    assert "Tus estadísticas" in html_cajero
    assert "panel-cajero-a" in html_cajero
    assert "panel-cajero-b" not in html_cajero
    assert "$ 363,00" in html_cajero
    assert "$ 605,00" not in html_cajero
    operaciones_cajero = html_cajero.split('id="dashboard-operation-rows">', 1)[
        1
    ].split("</tbody>", 1)[0]
    assert operaciones_cajero.count('data-operation-row="') == 1
    assert "panel-cajero-a" in operaciones_cajero


def test_admin_asigna_plan_al_negocio_y_cajero_lo_hereda(authenticated_client):
    client, _ = authenticated_client
    response = client.get("/usuarios/crear")
    assert response.status_code == 200
    assert b'value="core">Core' in response.data
    assert b'value="inventario">Inventario' in response.data

    for nombre, plan in (
        ("negocio-core-plan", "core"),
        ("negocio-inventario-plan", "inventario"),
    ):
        response = client.post(
            "/usuarios/crear",
            data={
                "username": nombre,
                "password": "clave-segura",
                "rol": "cliente",
                "plan": plan,
            },
        )
        assert response.status_code == 302

    with client.application.app_context():
        negocio_core = Usuario.query.filter_by(username="negocio-core-plan").one()
        negocio_inventario = Usuario.query.filter_by(
            username="negocio-inventario-plan"
        ).one()
        assert negocio_core.plan == "core"
        assert negocio_inventario.plan == "inventario"
        negocio_core_id = negocio_core.id

    client.get(f"/admin/seleccionar_tenant/{negocio_core_id}")
    response = client.post(
        "/usuarios/crear",
        data={
            "username": "cajero-core-plan",
            "password": "clave-segura",
            "rol": "cajero",
        },
    )
    assert response.status_code == 302
    with client.application.app_context():
        cajero_core = Usuario.query.filter_by(username="cajero-core-plan").one()
        assert cajero_core.tenant_id == negocio_core_id
        assert cajero_core.plan == "core"


def test_panel_core_muestra_resumen_basico_y_bloquea_inventario(
    authenticated_client, monkeypatch
):
    client, ids = authenticated_client
    import gufi_app.core.routes as core_routes

    monkeypatch.setattr(core_routes, "get_db_session", lambda: db.session)
    monkeypatch.setattr(core_routes, "init_cliente_db", lambda tenant_id: None)
    with client.application.app_context():
        negocio = db.session.get(Usuario, ids["tenant"])
        negocio.plan = "core"
        db.session.add(
            Movimiento(
                cliente_id=ids["cliente"],
                tipo="venta",
                monto=400,
                descripcion="Venta Core",
            )
        )
        db.session.commit()

    ingresar_como_cliente(client, monkeypatch)
    response = client.get("/panel")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "<h3>Estadísticas</h3>" in html
    assert "$ 400,00" in html
    assert "Las estadísticas están disponibles con el plan Inventario" not in html
    assert "Estadísticas de cajeros" not in html
    assert b"Abrir inventario" not in response.data

    response = client.get("/inventario/")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/panel")


def test_color_primario_configurado_se_aplica_al_tema_de_la_app(
    authenticated_client,
):
    client, ids = authenticated_client
    response = client.post(
        f"/clientes/configurar/{ids['tenant']}",
        data={
            "nombre_app": "Tienda colorida",
            "logo": "Logo_gufi.png",
            "color_primario": "#b02f76",
        },
    )
    assert response.status_code == 302
    client.get(f"/admin/seleccionar_tenant/{ids['tenant']}")

    response = client.get("/panel")
    assert response.status_code == 200
    assert b'data-primary-color="#b02f76"' in response.data
    assert b"app-theme.js" in response.data


def test_rutas_post_de_core(authenticated_client):
    client, ids = authenticated_client

    response = client.post(
        "/usuarios/crear",
        data={"username": "cajero-test", "password": "clave", "rol": "cajero"},
    )
    assert response.status_code == 302

    response = client.post(
        f"/clientes/configurar/{ids['tenant']}",
        data={
            "nombre_app": "Tienda test",
            "logo": "Logo_gufi.png",
            "color_primario": "#123456",
        },
    )
    assert response.status_code == 302

    response = client.post(
        "/clientes/crear",
        data={
            "nombre": "Luis",
            "apellido": "Prueba",
            "cuit": "20999999992",
            "direccion": "Calle test",
            "empresa": "Test",
        },
    )
    assert response.status_code == 302

    response = client.post(
        "/vender/registrar",
        data={
            "cliente_id": ids["cliente"],
            "tipo": "venta",
            "producto_id": "otros",
            "monto": "100",
            "pago_real": "120",
            "descripcion": "Venta de prueba",
        },
    )
    assert response.status_code == 302

    response = client.post(
        "/productos/crear",
        data={"nombre": "Producto nuevo", "precio": "150"},
    )
    assert response.status_code == 302

    response = client.post(
        f"/productos/editar/{ids['producto']}",
        data={"nombre": "Producto editado", "precio": "175"},
    )
    assert response.status_code == 302

    response = client.post(f"/productos/eliminar/{ids['producto']}")
    assert response.status_code == 302

    response = client.post("/juego/guardar", json={"puntaje": 250})
    assert response.status_code == 200
    assert response.json == {"status": "ok", "puntaje": 250}


def test_rutas_post_de_inventario(authenticated_client, monkeypatch):
    client, ids = authenticated_client
    import gufi_app.inventario.routes as inventario_routes

    monkeypatch.setattr(inventario_routes, "get_db_session", lambda: db.session)
    client.get(f"/admin/seleccionar_tenant/{ids['tenant']}")

    response = client.post(
        "/inventario/almacenes/nuevo",
        data={
            "nombre": "Depósito",
            "descripcion": "Segundo almacén",
            "avatar": "avatars/avatar_persona.svg",
            "color": "#c08000",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Depósito" in response.get_data(as_text=True)
    assert "--color-almacen: #c08000" in response.get_data(as_text=True)
    with client.application.app_context():
        almacen_creado = db.session.query(Almacen).filter_by(nombre="Depósito").one()
        assert almacen_creado.avatar == "avatars/avatar_persona.svg"
        assert almacen_creado.color == "#c08000"

    response = client.post(
        f"/inventario/almacenes/{ids['almacen']}/productos/agregar",
        data={"producto_id": ids["producto_disponible"], "cantidad": "3"},
    )
    assert response.status_code == 302

    response = client.post(
        f"/inventario/almacenes/{ids['almacen']}/productos/nuevo",
        data={
            "nombre": "Producto recién creado",
            "precio": "25.50",
            "cantidad": "2",
        },
    )
    assert response.status_code == 302

    response = client.post(
        f"/inventario/almacenes/{ids['almacen']}/productos/{ids['producto']}/cantidad",
        data={"cantidad": "8"},
    )
    assert response.status_code == 302

    response = client.post(
        f"/inventario/almacenes/{ids['almacen']}/productos/{ids['producto_disponible']}/quitar"
    )
    assert response.status_code == 302

    response = client.get(f"/inventario/almacenes/{ids['almacen']}")
    assert response.status_code == 200
    assert b"Producto test" in response.data
    assert b"Producto reci\xc3\xa9n creado" in response.data
    assert b">8<" in response.data
    assert response.data.index(b"Productos del almac\xc3\xa9n") < response.data.index(
        b"Crear producto nuevo"
    )


def test_cupos_por_plan_y_administrador_de_negocio(authenticated_client, monkeypatch):
    client, ids = authenticated_client
    import gufi_app.core.routes as core_routes
    import gufi_app.inventario.routes as inventario_routes

    monkeypatch.setattr(core_routes, "get_db_session", lambda: db.session)
    monkeypatch.setattr(inventario_routes, "get_db_session", lambda: db.session)
    ingresar_como_cliente(client, monkeypatch)

    response = client.post(
        "/usuarios/crear",
        data={
            "username": "admin-negocio",
            "password": "clave-admin",
            "rol": "administrador",
        },
    )
    assert response.status_code == 302
    response = client.post(
        "/usuarios/crear",
        data={
            "username": "admin-negocio-extra",
            "password": "clave-admin",
            "rol": "administrador",
        },
    )
    assert response.status_code == 302
    response = client.post(
        "/usuarios/crear",
        data={"username": "cliente-anidado", "password": "clave", "rol": "cliente"},
    )
    assert response.status_code == 302

    with client.application.app_context():
        admin_negocio = Usuario.query.filter_by(username="admin-negocio").one()
        assert admin_negocio.rol == "administrador"
        assert admin_negocio.tenant_id == ids["tenant"]
        assert Usuario.query.filter_by(username="admin-negocio-extra").count() == 0
        assert Usuario.query.filter_by(username="cliente-anidado").count() == 0

    for index in range(5):
        response = client.post(
            "/usuarios/crear",
            data={
                "username": f"cajero-cupo-{index}",
                "password": "clave",
                "rol": "cajero",
            },
        )
        assert response.status_code == 302

    client.get("/logout")
    response = client.post(
        "/login",
        data={"username": "admin-negocio", "password": "clave-admin"},
    )
    assert response.status_code == 302
    assert client.get("/usuarios").status_code == 200
    assert client.get("/inventario/stock").status_code == 200

    response = client.post(
        "/usuarios/crear",
        data={
            "username": "cliente-anidado-admin",
            "password": "clave",
            "rol": "cliente",
        },
    )
    assert response.status_code == 302
    response = client.post(
        "/usuarios/crear",
        data={
            "username": "admin-negocio-desde-admin",
            "password": "clave",
            "rol": "administrador",
        },
    )
    assert response.status_code == 302

    response = client.post(
        "/usuarios/crear",
        data={
            "username": "cajero-cupo-5",
            "password": "clave",
            "rol": "cajero",
        },
    )
    assert response.status_code == 302
    response = client.post(
        "/usuarios/crear",
        data={
            "username": "cajero-cupo-6",
            "password": "clave",
            "rol": "cajero",
        },
    )
    assert response.status_code == 302
    with client.application.app_context():
        assert (
            Usuario.query.filter_by(
                rol="cajero", tenant_id=ids["tenant"], activo=True
            ).count()
            == 6
        )
        assert Usuario.query.filter_by(username="cliente-anidado-admin").count() == 0
        assert (
            Usuario.query.filter_by(username="admin-negocio-desde-admin").count() == 0
        )


def test_plan_core_limita_cajeros_y_no_permite_crear_otros_roles(
    authenticated_client, monkeypatch
):
    client, ids = authenticated_client
    with client.application.app_context():
        tenant = db.session.get(Usuario, ids["tenant"])
        tenant.plan = "core"
        db.session.commit()

    ingresar_como_cliente(client, monkeypatch)
    response = client.get("/usuarios/crear")
    assert b"Administrador del negocio" not in response.data
    assert b"Cliente (due\xc3\xb1o del negocio)" not in response.data

    response = client.post(
        "/usuarios/crear",
        data={
            "username": "admin-core-no",
            "password": "clave",
            "rol": "administrador",
        },
    )
    assert response.status_code == 302
    for index in range(3):
        response = client.post(
            "/usuarios/crear",
            data={
                "username": f"cajero-core-{index}",
                "password": "clave",
                "rol": "cajero",
            },
        )
        assert response.status_code == 302

    response = client.post(
        "/usuarios/crear",
        data={
            "username": "cajero-core-extra",
            "password": "clave",
            "rol": "cajero",
        },
    )
    assert response.status_code == 302
    with client.application.app_context():
        assert (
            Usuario.query.filter_by(
                rol="cajero", tenant_id=ids["tenant"], activo=True
            ).count()
            == 3
        )
        assert Usuario.query.filter_by(username="admin-core-no").count() == 0


def test_plan_inventario_limita_a_dos_almacenes(authenticated_client, monkeypatch):
    client, _ = authenticated_client
    import gufi_app.core.routes as core_routes
    import gufi_app.inventario.routes as inventario_routes

    monkeypatch.setattr(core_routes, "get_db_session", lambda: db.session)
    monkeypatch.setattr(inventario_routes, "get_db_session", lambda: db.session)
    ingresar_como_cliente(client, monkeypatch)
    with client.application.app_context():
        db.session.query(ProductoAlmacen).delete()
        db.session.query(Almacen).delete()
        db.session.commit()

    for nombre in ("Principal", "Sucursal"):
        response = client.post(
            "/inventario/almacenes/nuevo",
            data={"nombre": nombre},
        )
        assert response.status_code == 302

    response = client.post(
        "/inventario/almacenes/nuevo",
        data={"nombre": "Tercer almacén"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "permite hasta 2 almacenes" in response.get_data(as_text=True)
    assert client.get("/inventario/almacenes/nuevo").status_code == 302
    with client.application.app_context():
        assert db.session.query(Almacen).count() == 2


def test_crear_usuario_guarda_avatar_o_imagen_personalizada(
    authenticated_client, monkeypatch
):
    client, ids = authenticated_client
    import gufi_app.core.routes as core_routes

    monkeypatch.setattr(core_routes, "get_db_session", lambda: db.session)
    ingresar_como_cliente(client, monkeypatch)

    response = client.get("/usuarios/crear")
    assert b"Cliente especial" not in response.data
    assert b'<select id="avatar" name="avatar">' in response.data
    assert b"Avatar 1" in response.data
    assert b"avatars/avatar5.jpg" in response.data
    assert b'id="permisos-administrador" hidden disabled' in response.data

    response = client.post(
        "/usuarios/crear",
        data={
            "username": "usuario-avatar-persona",
            "password": "clave-avatar",
            "rol": "cajero",
            "avatar": "avatars/avatar_persona.svg",
        },
    )
    assert response.status_code == 302

    response = client.post(
        "/usuarios/crear",
        data={
            "username": "usuario-avatar-foto",
            "password": "clave-avatar",
            "rol": "cajero",
            "avatar": "avatars/avatar_unisex.svg",
            "avatar_archivo": (BytesIO(b"imagen de prueba"), "perfil.png"),
        },
    )
    assert response.status_code == 302

    response = client.post(
        "/usuarios/crear",
        data={
            "username": "usuario-avatar-jpg",
            "password": "clave-avatar",
            "rol": "cajero",
            "avatar": "avatars/avatar2.jpg",
        },
    )
    assert response.status_code == 302

    with client.application.app_context():
        usuario_dorado = Usuario.query.filter_by(
            username="usuario-avatar-persona"
        ).one()
        usuario_foto = Usuario.query.filter_by(username="usuario-avatar-foto").one()
        usuario_jpg = Usuario.query.filter_by(username="usuario-avatar-jpg").one()
        assert usuario_dorado.avatar == "avatars/avatar_persona.svg"
        assert usuario_foto.avatar.startswith("uploads/avatars/")
        assert usuario_jpg.avatar == "avatars/avatar2.jpg"
        assert Path(client.application.static_folder, usuario_foto.avatar).is_file()
        assert usuario_foto.tenant_id == ids["tenant"]

    response = client.post(
        "/usuarios/crear",
        data={
            "username": "usuario-no-especial",
            "password": "clave-avatar",
            "rol": "cajero",
            "avatar": "avatars/avatar_dorado.svg",
        },
        follow_redirects=True,
    )
    assert "Seleccioná uno de los avatares disponibles." in response.get_data(
        as_text=True
    )


def test_editar_cuenta_guarda_perfil_y_aplica_permisos(
    authenticated_client, monkeypatch
):
    client, ids = authenticated_client
    import gufi_app.core.routes as core_routes

    monkeypatch.setattr(core_routes, "get_db_session", lambda: db.session)
    monkeypatch.setattr(core_routes, "init_cliente_db", lambda tenant_id: None)
    ingresar_como_cliente(client, monkeypatch)

    response = client.post(
        "/usuarios/crear",
        data={
            "username": "admin-negocio-editar",
            "password": "clave-admin",
            "rol": "administrador",
        },
    )
    assert response.status_code == 302
    with client.application.app_context():
        usuario = Usuario.query.filter_by(username="admin-negocio-editar").one()
        usuario_id = usuario.id

    response = client.get(f"/usuarios/{usuario_id}/editar")
    assert response.status_code == 200
    assert b"Permisos del administrador del negocio" in response.data
    response = client.post(
        f"/usuarios/{usuario_id}/editar",
        data={
            "username": "admin-negocio-editado",
            "nombre": "Nombre",
            "apellido": "Apellido",
            "email": "admin@example.com",
            "telefono": "555-0101",
            "legajo": "ERP-01",
            "avatar": "avatars/avatar4.jpg",
            "activo": "1",
            "permisos_configurados": "1",
            "puede_crear_productos": "1",
        },
    )
    assert response.status_code == 302

    with client.application.app_context():
        usuario = db.session.get(Usuario, usuario_id)
        assert usuario.nombre == "Nombre"
        assert usuario.apellido == "Apellido"
        assert usuario.email == "admin@example.com"
        assert usuario.telefono == "555-0101"
        assert usuario.legajo == "ERP-01"
        assert usuario.avatar == "avatars/avatar4.jpg"
        assert usuario.check_password("clave-admin")
        assert usuario.puede_crear_productos
        assert not usuario.puede_operar_caja
        assert not usuario.puede_gestionar_stock
        assert not usuario.puede_crear_cajeros

    client.get("/logout")
    response = client.post(
        "/login",
        data={"username": "admin-negocio-editado", "password": "clave-admin"},
    )
    assert response.status_code == 302
    assert client.get("/productos/crear").status_code == 200
    assert client.get("/punto-de-venta").status_code == 302
    assert (
        client.post(
            "/usuarios/crear",
            data={
                "username": "cajero-sin-permiso",
                "password": "clave",
                "rol": "cajero",
            },
        ).status_code
        == 302
    )
    assert (
        client.post(
            f"/inventario/almacenes/{ids['almacen']}/productos/"
            f"{ids['producto']}/cantidad",
            data={"cantidad": "2"},
        ).status_code
        == 302
    )
    with client.application.app_context():
        assert Usuario.query.filter_by(username="cajero-sin-permiso").first() is None


def test_administrador_con_permiso_completo_puede_abrir_caja(
    authenticated_client, monkeypatch
):
    client, _ = authenticated_client
    import gufi_app.core.routes as core_routes

    monkeypatch.setattr(core_routes, "get_db_session", lambda: db.session)
    monkeypatch.setattr(core_routes, "init_cliente_db", lambda tenant_id: None)
    ingresar_como_cliente(client, monkeypatch)
    response = client.post(
        "/usuarios/crear",
        data={
            "username": "admin-caja",
            "password": "clave-caja",
            "rol": "administrador",
        },
    )
    assert response.status_code == 302
    with client.application.app_context():
        usuario = Usuario.query.filter_by(username="admin-caja").one()
        usuario_id = usuario.id

    client.get("/logout")
    response = client.post(
        "/login",
        data={"username": "admin-caja", "password": "clave-caja"},
    )
    assert response.status_code == 302
    assert client.get("/cajas").status_code == 200
    response = client.post(
        "/cajas/abrir",
        data={
            "cajero_id": str(usuario_id),
            "cajero_password": "clave-caja",
            "monto_inicial": "0",
        },
    )
    assert response.status_code == 302
    assert client.get("/punto-de-venta").status_code == 200


def test_crear_negocio_con_data_demo_ejecuta_cargador(
    authenticated_client, monkeypatch
):
    client, _ = authenticated_client
    import gufi_app.demo_data as demo_data

    cargas = []
    monkeypatch.setattr(demo_data, "cargar_datos_demo_cliente", cargas.append)
    response = client.post(
        "/usuarios/crear",
        data={
            "username": "negocio-con-demo",
            "password": "clave-demo",
            "rol": "cliente",
            "plan": "inventario",
            "data_demo": "1",
        },
    )
    assert response.status_code == 302
    with client.application.app_context():
        negocio = Usuario.query.filter_by(username="negocio-con-demo").one()
        assert cargas == [negocio.id]


def test_marca_se_configura_al_crear_y_editar_el_negocio(authenticated_client):
    client, _ = authenticated_client
    response = client.post(
        "/usuarios/crear",
        data={
            "username": "negocio-marca",
            "password": "clave-marca",
            "rol": "cliente",
            "plan": "inventario",
            "nombre_app": "Almacén Norte",
            "logo": "logos/norte.png",
            "color_primario": "#206040",
        },
    )
    assert response.status_code == 302
    with client.application.app_context():
        negocio = Usuario.query.filter_by(username="negocio-marca").one()
        negocio_id = negocio.id
        marca = db.session.get(ConfiguracionCliente, negocio_id)
        assert marca.nombre_app == "Almacén Norte"
        assert marca.logo == "logos/norte.png"
        assert marca.color_primario == "#206040"

    response = client.get(f"/usuarios/{negocio_id}/editar")
    assert response.status_code == 200
    assert b'id="marca-negocio"' in response.data
    assert b'value="logos/norte.png"' in response.data
    response = client.post(
        f"/usuarios/{negocio_id}/editar",
        data={
            "username": "negocio-marca",
            "nombre_app": "Almacén Sur",
            "logo": "logos/sur.png",
            "color_primario": "#604020",
            "avatar": "avatars/avatar_unisex.svg",
            "activo": "1",
        },
    )
    assert response.status_code == 302
    with client.application.app_context():
        marca = db.session.get(ConfiguracionCliente, negocio_id)
        assert marca.nombre_app == "Almacén Sur"
        assert marca.logo == "logos/sur.png"
        assert marca.color_primario == "#604020"


def test_navegacion_persistente_y_enlace_home_global(authenticated_client):
    client, _ = authenticated_client
    response = client.get("/panel")
    assert response.status_code == 200
    assert b"Volver al Home" in response.data
    assert b"Almacenes (seleccion" not in response.data

    response = client.get("/productos")
    assert response.status_code == 200
    assert b"data-gufi-menu-toggle" in response.data
    assert b"Inicio / Home" in response.data


def test_lista_productos_muestra_paginacion_de_diez(authenticated_client):
    client, _ = authenticated_client
    with client.application.app_context():
        db.session.add_all(
            [
                Producto(nombre=f"Producto paginado {indice}", precio=10)
                for indice in range(9)
            ]
        )
        db.session.commit()

    response = client.get("/productos")
    assert response.status_code == 200
    assert "Página 1 de 2 · 12 productos".encode() in response.data


def test_pos_autoriza_sobreventa_y_calcula_descuento_sin_iva(
    authenticated_client, monkeypatch
):
    client, ids = authenticated_client
    ingresar_como_cliente(client, monkeypatch)
    with client.application.app_context():
        db.session.add(
            ProductoAlmacen(
                almacen_id=ids["almacen"],
                producto_id=ids["producto_disponible"],
                cantidad=0,
            )
        )
        db.session.commit()

    response = client.post(
        "/cajas/abrir",
        data={
            "cajero_id": ids["tenant"],
            "cajero_password": "clave-segura",
            "monto_inicial": "1000",
        },
    )
    assert response.status_code == 302

    response = client.get("/punto-de-venta")
    assert response.status_code == 200
    assert b'data-stock="0"' in response.data
    assert b"(stock: 0, Principal)" not in response.data

    items = [
        {
            "producto_id": ids["producto"],
            "almacen_id": ids["almacen"],
            "cantidad": 5,
        }
    ]
    response = client.post(
        "/punto-de-venta/registrar",
        data={
            "cliente_id": ids["cliente"],
            "items_json": json.dumps(items),
            "efectivo_entregado": "450",
            "debito": "0",
            "descuento_porcentaje": "10",
            "descuento_fijo": "0",
            "incluir_iva": "0",
        },
        follow_redirects=True,
    )
    assert b"Se requiere la clave v\xc3\xa1lida" in response.data
    with client.application.app_context():
        assert db.session.query(VentaPOS).count() == 0

    response = client.post(
        "/punto-de-venta/registrar",
        data={
            "cliente_id": ids["cliente"],
            "items_json": json.dumps(items),
            "efectivo_entregado": "450",
            "debito": "0",
            "descuento_porcentaje": "10",
            "descuento_fijo": "0",
            "incluir_iva": "0",
            "supervisor_password": "clave-incorrecta",
        },
        follow_redirects=True,
    )
    assert b"Se requiere la clave v\xc3\xa1lida" in response.data
    with client.application.app_context():
        assert db.session.query(VentaPOS).count() == 0

    response = client.post(
        "/punto-de-venta/registrar",
        data={
            "cliente_id": ids["cliente"],
            "items_json": json.dumps(items),
            "efectivo_entregado": "450",
            "debito": "0",
            "descuento_porcentaje": "10",
            "descuento_fijo": "0",
            "incluir_iva": "0",
            "supervisor_password": "clave-segura",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with client.application.app_context():
        venta = db.session.query(VentaPOS).one()
        assert venta.subtotal == 500
        assert venta.descuento == 50
        assert venta.iva_porcentaje == 0
        assert venta.iva == 0
        assert venta.total == 450
        assert (
            db.session.query(ProductoAlmacen)
            .filter_by(almacen_id=ids["almacen"], producto_id=ids["producto"])
            .one()
            .cantidad
            == -1
        )


def test_pos_aplica_descuento_fijo_antes_del_iva(authenticated_client, monkeypatch):
    client, ids = authenticated_client
    ingresar_como_cliente(client, monkeypatch)
    response = client.post(
        "/cajas/abrir",
        data={
            "cajero_id": ids["tenant"],
            "cajero_password": "clave-segura",
            "monto_inicial": "1000",
        },
    )
    assert response.status_code == 302
    response = client.get("/punto-de-venta")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    cliente_select = html.split('<select id="clienteId"', 1)[1].split("</select>", 1)[0]
    assert "selected" in cliente_select
    assert "Consumidor final" in cliente_select
    assert html.index('<select id="clienteId"') < html.index(
        '<label for="almacenSelect">'
    )

    items = [
        {
            "producto_id": ids["producto"],
            "almacen_id": ids["almacen"],
            "cantidad": 2,
        }
    ]
    response = client.post(
        "/punto-de-venta/registrar",
        data={
            "cliente_id": ids["cliente"],
            "items_json": json.dumps(items),
            "efectivo_entregado": "223.85",
            "debito": "0",
            "descuento_porcentaje": "0",
            "descuento_fijo": "15",
            "incluir_iva": "1",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with client.application.app_context():
        venta = db.session.query(VentaPOS).one()
        assert venta.subtotal == 200
        assert venta.descuento == 15
        assert venta.iva_porcentaje == 21
        assert venta.iva == 38.85
        assert venta.total == 223.85


def test_crear_cliente_permite_elegir_avatar(authenticated_client):
    client, _ = authenticated_client
    response = client.post(
        "/clientes/crear",
        data={
            "nombre": "Marta",
            "apellido": "Avatar",
            "cuit": "20999999998",
            "avatar": "avatars/avatar_dorado.svg",
        },
    )
    assert response.status_code == 302
    with client.application.app_context():
        cliente = Cliente.query.filter_by(cuit="20999999998").one()
        assert cliente.avatar == "avatars/avatar_dorado.svg"


def test_consumidor_final_aparece_en_clientes_y_muestra_compras(
    authenticated_client, monkeypatch
):
    client, _ = authenticated_client
    ingresar_como_cliente(client, monkeypatch)

    listado = client.get("/clientes")
    assert listado.status_code == 200
    assert b"Consumidor" in listado.data
    assert b"Final" in listado.data

    with client.application.app_context():
        consumidor = Cliente.query.filter_by(es_consumidor_final=True).one()
        consumidor_id = consumidor.id
        db.session.add(
            Movimiento(
                cliente_id=consumidor_id,
                tipo="venta",
                monto=425.50,
                descripcion="Compra en punto de venta",
            )
        )
        db.session.commit()

    dashboard = client.get(f"/clientes/{consumidor_id}")
    assert dashboard.status_code == 200
    assert b"Consumidor Final" in dashboard.data
    assert b"$ 425,50" in dashboard.data
    assert b"Compra en punto de venta" in dashboard.data
