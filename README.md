# GufiGestion ERP

Sistema de gestión (ERP) multi-cliente pensado para microemprendimientos y pequeños negocios. Permite administrar clientes, productos, ventas, devoluciones y pagos, con **bases de datos independientes por cliente** y **backups automáticos**.

---

## 📋 Características principales

- **Multi-cliente (multi-tenant):** cada cliente (dueño de negocio) tiene su propia base de datos SQLite, aislada del resto.
- **Roles y permisos:**
  - `admin`: administrador global del sistema. Puede gestionar todos los clientes.
  - `cliente`: dueño del negocio. Administra sus propios usuarios, productos y clientes.
  - `cajero`: solo puede registrar ventas y consultar productos de su cliente.
- **Gestión de clientes:** alta, edición y dashboard con resumen de ventas, devoluciones y pagos.
- **Gestión de productos:** alta, edición, eliminación con registro de auditoría (quién eliminó y cuándo).
- **Ventas:** registro de ventas con selección de producto, cálculo de vuelto y pago real.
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
pip install flask flask-login flask-sqlalchemy werkzeug pre-commit
```

### 4. Ejecutar la aplicación

```bash
python run.py
```

La app va a estar disponible en:

- **Local:** `http://127.0.0.1:5000`
- **Red local:** `http://<tu-ip>:5000`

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
