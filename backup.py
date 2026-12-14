import shutil
import os
import subprocess
from datetime import datetime

# Ruta de la carpeta del repo de backups (la que creaste)
BACKUP_REPO_PATH = "D:/Proyectos/GufiGestion-Backups"

# Ruta de la base de datos (dentro de la carpeta instance)
DB_SOURCE = os.path.join(os.path.dirname(__file__), "instance", "gufigestion.db")

# Nombre del archivo de backup con fecha
DB_DEST = os.path.join(
    BACKUP_REPO_PATH, f"gufigestion_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
)

# 1. Verificar que la DB existe
if not os.path.exists(DB_SOURCE):
    print(f"❌ No se encontró la base de datos en: {DB_SOURCE}")
    print("   Asegurate de haber ejecutado la app al menos una vez para crearla.")
    exit(1)

# 2. Copiar la DB a la carpeta de backups
shutil.copy2(DB_SOURCE, DB_DEST)
print(f"✅ Base de datos copiada a: {DB_DEST}")

# 3. Subir a GitHub
try:
    os.chdir(BACKUP_REPO_PATH)
    subprocess.run(["git", "add", "."], check=True)
    subprocess.run(
        [
            "git",
            "commit",
            "-m",
            f"Backup DB {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        ],
        check=True,
    )
    subprocess.run(["git", "push", "origin", "main"], check=True)
    print("✅ Backup subido a GitHub correctamente.")
except subprocess.CalledProcessError as e:
    print(f"❌ Error al subir a GitHub: {e}")
except Exception as e:
    print(f"❌ Error inesperado: {e}")
