# GufiGestion ERP

Sistema de gestión (ERP) multi-cliente pensado para microemprendimientos y pequeños negocios. Permite administrar clientes, productos, ventas, devoluciones y pagos, con **bases de datos independientes por cliente** y **backups automáticos**.

---

## 📋 Características principales

- **Multi-cliente (multi-tenant):** cada cliente (dueño de negocio) tiene su propia base de datos SQLite, aislada del resto.
- **Roles y permisos:**
  - `admin`: administrador global del sistema. Puede gestionar todos los clientes.
  - `cliente`: dueño del negocio. Administra sus propios usuarios, productos y clientes.
  - `administrador`: usuario adicional del negocio disponible en Inventario; puede crear cajeros y administrar el stock.
  - `cajero`: solo puede registrar ventas y consultar productos de su cliente.
- **Límites por plan:** Core admite hasta 3 cajeros y cuenta al dueño como único administrador. Inventario admite hasta 6 cajeros, 2 administradores contando al dueño y 2 almacenes.
- **Gestión de clientes:** alta, edición y dashboard con resumen de ventas, devoluciones y pagos.
- **Gestión de productos:** alta, edición, eliminación con registro de auditoría (quién eliminó y cuándo).
- **Inventario por almacenes:** permite crear almacenes, asignar o crear productos y controlar el stock por ubicación.
- **Punto de venta:** carrito con varios productos, búsqueda por ID o descripción, selección de almacén, descuento transaccional del stock, IVA del 21% y pagos mixtos en efectivo y débito.
- **Cajas por cajero:** apertura con validación de usuario y contraseña, cambio inicial, cajas simultáneas para distintos cajeros y cierre con conteo físico.
- **Estadísticas de cajeros:** ventas y unidades por día, detalle cronológico de operaciones y seguimiento de cobros y cierres para dueños y administradores.
- **Acceso de cajeros:** cada cajero tiene su propio usuario y contraseña y opera dentro del negocio al que fue asignado.
- **Fotos de productos:** carga desde la PC en JPG, PNG o WEBP (máximo 5 MB).
- **Backups automáticos:** copia diaria de todas las bases de datos a un repositorio privado de GitHub.
- **Personalización por cliente:** logo, nombre de la app y color primario configurables.
- **Juego retro integrado:** un pequeño platformer para que los cajeros se distraigan en el recreo.
- **CI/CD:** integración continua con GitHub Actions y `pre-commit` para garantizar calidad y seguridad del código.

---

## 🛠️ Tecnologías utilizadas

- **Backend:** Python 3.12, Flask, Flask-Login, Flask-SQLAlchemy
- **Base de datos:** SQLite (una por cliente)
- **Frontend:** HTML, CSS, JavaScript (vanilla)
- **Control de versiones:** Git + GitHub
- **Calidad de código:** `pre-commit`, `black`, `ruff`
- **CI:** GitHub Actions
- **Backups:** script automático con Git + Cloudflare Tunnel (opcional para acceso remoto)

---

## 📁 Estructura del proyecto

```
GufiGestion/
├── .github/
│   └── workflows/
│       └── ci.yml               # Workflow de CI (pre-commit + tests)
├── gufi_app/
│   ├── __init__.py              # Fábrica de la app y rutas
│   ├── models.py                # Modelos de SQLAlchemy
│   ├── static/                  # Logos, imágenes del juego, etc.
│   └── templates/               # Plantillas Jinja2
├── instance/
│   ├── gufigestion.db           # Base de datos principal (usuarios y tenants)
│   └── clientes/
│       └── cliente_<id>.db      # Una base de datos por cliente
├── tools/
│   └── cloudflared.exe          # Túnel para acceso público (opcional)
├── .gitignore
├── .pre-commit-config.yaml
├── backup_automatico.py         # Script de backup diario
├── config.py
├── requirements.txt             # Dependencias del proyecto
├── run.py                       # Punto de entrada
└── README.md
```

---

## 🚀 Instalación y ejecución

### 1. Clonar el repositorio

```bash
git clone https://github.com/GustavoGAyala/GufiGestion.git
cd GufiGestion
```

### 2. Crear y activar el entorno virtual

```bash
python -m venv venv
source venv/Scripts/activate     # Git Bash en Windows
# o
venv\Scripts\activate            # CMD / PowerShell
```

### 3. Instalar dependencias

```bash
pip install -r requirements.txt
```

Si no existe `requirements.txt`, instalá manualmente:

```bash
pip install flask flask-login flask-sqlalchemy werkzeug qrcode pre-commit pillow zxing-cpp
```

### 4. Ejecutar la aplicación

```bash
python run.py
```

La app va a estar disponible en:

- **Red local:** `http://192.168.100.2:5000`

Los QR de productos usan por defecto `http://192.168.100.2:5000`, por lo que la
PC y el celular deben estar en la misma red y esa debe ser la IP local de la PC.
Si la IP cambia, configurá `GUFI_PUBLIC_URL` antes de iniciar la app y volvé a
generar/imprimir los QR:

```bash
GUFI_PUBLIC_URL="http://192.168.100.2:5000" python run.py
```

El escáner del POS está habilitado y usa la cámara del dispositivo. El acceso a
la cámara requiere HTTPS (o localhost) y un navegador compatible con
`BarcodeDetector`; desde un celular, una IP local servida por HTTP puede abrir la
ficha del producto, pero el navegador normalmente bloquea el acceso a la cámara
en vivo. Si el navegador no permite el escaneo en vivo, el POS ofrece tomar una
foto del código QR y leerla en el servidor.

Al escanear un QR se abre primero la ficha pública del producto con su imagen,
descripción y precio. Los usuarios autorizados pueden agregarlo desde esa ficha
si tienen una caja abierta. Desde el Punto de venta, el botón de escaneo agrega
el producto directamente a la venta en curso.

La raíz muestra el login. Al crear un usuario con rol **Cliente**, el
administrador puede asignarle **Core** o **Inventario**; los cajeros heredan el
plan de su negocio. Core muestra las estadísticas básicas del negocio, mientras
que Inventario habilita almacenes, Punto de venta y estadísticas de caja. Los
valores anteriores `basico` y `pro` siguen aceptándose como alias de `core` e
`inventario`.

Los dueños y administradores del negocio no pueden crear cuentas con rol
**Cliente** desde **Gestionar usuarios**. Los clientes comerciales que se usan
en ventas se cargan como registros del negocio, no como cuentas de usuario.

`GUFI_PLAN` se conserva como plan predeterminado para cuentas de demostración y
bases existentes. Para iniciar con Core desde Git Bash:

```bash
GUFI_PLAN=core venv/Scripts/python.exe run.py
```

En Windows PowerShell, configurá `$env:GUFI_PLAN = "core"` antes de ejecutar
`python run.py`.

Los datos de demostración se cargan por defecto en el usuario de prueba `cliente`:
10 clientes, 100 productos con imágenes `001.jpg` a `100.jpg` y un almacén demo.
Guardá esas imágenes en `gufi_app/static/`. Para desactivar la carga automática
desde Git Bash, iniciá con:

```bash
GUFI_DEMO_DATA=false venv/Scripts/python.exe run.py
```

Desactivarla evita nuevas cargas o actualizaciones de datos demo, pero no borra
datos ya guardados.

Al registrar una venta con un producto, elegí el almacén, el producto y la
cantidad en **Punto de venta**. Cada precio de producto se toma como neto; el
sistema suma y desglosa el 21% de IVA. El stock se descuenta solo si el cobro
completo se puede registrar.

Desde **Cajas**, se selecciona el cajero, se confirma su contraseña y se ingresa
el cambio inicial. Cada cajero puede tener una caja abierta; se pueden abrir
cajas simultáneas para cajeros distintos y cambiar cuál se usa desde el listado.
En el POS se puede dividir el total entre efectivo y débito; el cambio se calcula
sobre el efectivo entregado y el saldo esperado suma únicamente el efectivo
aplicado a la venta, no el débito ni el cambio devuelto. Al cerrar, se ingresa
el efectivo contado y se muestra la diferencia respecto del saldo esperado.

Creá los cajeros desde **Gestionar usuarios**, dentro del negocio que les
corresponde. El usuario y contraseña creados les permiten iniciar sesión y
abrir su propia caja. La ruta antigua `/vender` redirige al nuevo Punto de venta.
El administrador puede seleccionar un negocio y ver todas sus cajas; el dueño
del negocio solo ve su caja y las de sus cajeros asignados. Las ventas nuevas
requieren autenticar al cajero de la caja y quedan atribuidas a esa persona. Las
operaciones históricas que quedaron registradas directamente a nombre del admin
se conservan para consulta administrativa, pero no se exponen al negocio. Punto
de venta y Cajas usan el nombre y logo configurados para ese cliente. Los precios
se muestran en formato argentino, por ejemplo `$ 1.234,56`.

El **Panel** muestra primero el resumen de ventas y diferencias y debajo el
detalle de cajeros. El administrador ve todos los negocios y cajeros; cada
dueño ve su negocio y sus cajeros; cada cajero solo ve sus propios resultados.
En **Estadísticas**, el administrador puede comparar los cajeros del negocio
seleccionado o ver rankings globales de negocios activos: mayores ventas, más
unidades y menor suma de diferencias absolutas. Desde el ranking global se
puede abrir el detalle diario de cualquier cajero. Las diferencias se calculan
sobre cajas cerradas; la vista también muestra la diferencia neta entre
sobrantes y faltantes. En el detalle diario, dueños y administradores pueden
abrir una fecha para ver cada operación en orden horario y revisar su estado de
cobro y caja; los cajeros conservan la vista resumida día por día.

### 5. Usuarios por defecto

| Usuario | Contraseña | Rol |
| :--- | :--- | :--- |
| `admin` | `admin123` | Admin global |
| `uli` | `uli` | Admin global |
| `administrador` | `administrador` | Admin global |
| `cliente` | `cliente` | Cliente (dueño) |
| `cajero` | `cajero` | Cajero |

> ⚠️ **Importante:** cambiá estas contraseñas antes de usar el sistema en producción.

---

## 🔒 Seguridad y aislamiento de datos

- Cada cliente tiene su propio archivo `.db` en `instance/clientes/`.
- La base principal (`instance/gufigestion.db`) solo guarda usuarios y configuración de tenants.
- Los backups se suben a un repositorio privado (`GufiGestion-Backups`).
- Las bases de datos **no se suben al repositorio principal** (están en `.gitignore`).

---

## 🧪 Calidad de código y CI

### `pre-commit`

El proyecto usa `pre-commit` para ejecutar hooks antes de cada commit:

- `trailing-whitespace`: elimina espacios al final de las líneas.
- `end-of-file-fixer`: asegura que los archivos terminen con una línea nueva.
- `check-yaml`: valida archivos YAML.
- `detect-private-key`: evita subir claves privadas.
- `black`: formatea el código Python.
- `ruff`: linter rápido que detecta errores y código no idiomático.

Para instalar los hooks:

```bash
pre-commit install
```

Para ejecutarlos manualmente:

```bash
pre-commit run --all-files
```

### GitHub Actions

Cada push a `main` o Pull Request ejecuta el workflow `CI Pipeline`, que:

1. Instala dependencias.
2. Ejecuta `pre-commit`.
3. Ejecuta tests (si existen).

---

## 💾 Backups automáticos

El script `backup_automatico.py` copia todas las bases de datos (la principal y las de cada cliente) a la carpeta `D:/Proyectos/GufiGestion-Backups` y las sube a GitHub.

Se ejecuta automáticamente cada 24 horas mientras la app esté corriendo.

Para forzar un backup manual:

```bash
python backup_automatico.py
```

---

## 🌐 Acceso remoto (opcional)

Para acceder a la app desde otro hogar o red, podés usar **Cloudflare Tunnel**:

```bash
tools/cloudflared.exe tunnel --url http://localhost:5000
```

Eso genera una URL pública temporal (ej: `https://algo-random.trycloudflare.com`).

> ⚠️ La URL es temporal y pública. No la compartas con desconocidos.

---

## 📌 Roadmap

- [ ] Reportes de ventas por período.
- [ ] Exportación de datos a CSV/Excel.
- [ ] Notificaciones por email.
- [ ] Integración con Mercado Pago.
- [ ] Instalador automático (estilo Frappe).
- [ ] Migración a PostgreSQL para producción.

---

## 🤝 Contribuciones

Las contribuciones son bienvenidas. Si querés colaborar:

1. Hacé un fork del repositorio.
2. Creá una rama para tu feature (`git checkout -b feature/nueva-funcionalidad`).
3. Hacé commit de tus cambios (`git commit -m "Agrego nueva funcionalidad"`).
4. Hacé push a la rama (`git push origin feature/nueva-funcionalidad`).
5. Abrí un Pull Request.

---

## 📄 Licencia

Este proyecto está bajo la Licencia MIT. Consultá el archivo `LICENSE` para más detalles.

---

## 📬 Contacto

- **Autor:** Gustavo G. Ayala
- **GitHub:** [@GustavoGAyala](https://github.com/GustavoGAyala)
- **LinkedIn:** [Gustavo Gabriel Ayala](https://www.linkedin.com/in/gustavo-gabriel-ayala-734158248/)

---

> **GufiGestion** — La gestión de tu negocio, simple y segura.
