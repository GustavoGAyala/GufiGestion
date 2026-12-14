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

GufiGestion/
├── .github/
│ └── workflows/
│ └── ci.yml # Workflow de CI (pre-commit + tests)
├── gufi_app/
│ ├── init.py # Fábrica de la app y rutas
│ ├── models.py # Modelos de SQLAlchemy
│ ├── static/ # Logos, imágenes del juego, etc.
│ └── templates/ # Plantillas Jinja2
├── instance/
│ ├── gufigestion.db # Base de datos principal (usuarios y tenants)
│ └── clientes/
│ └── cliente_<id>.db # Una base de datos por cliente
├── tools/
│ └── cloudflared.exe # Túnel para acceso público (opcional)
├── .gitignore
├── .pre-commit-config.yaml
├── backup_automatico.py # Script de backup diario
├── config.py
├── requirements.txt # Dependencias del proyecto
├── run.py # Punto de entrada
└── README.md
