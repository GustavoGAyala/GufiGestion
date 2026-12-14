import os
import shutil
import subprocess
import threading
import time
from datetime import datetime

BACKUP_REPO_PATH = "D:/Proyectos/GufiGestion-Backups"
DB_FOLDER = os.path.join(os.path.dirname(__file__), "instance", "clientes")
DB_MAIN = os.path.join(os.path.dirname(__file__), "instance", "gufigestion.db")
INTERVALO_HORAS = 24


def hacer_backup():
    """Copia todas las bases de datos al repo de backups y las sube a GitHub."""
    try:
        if not os.path.exists(DB_MAIN):
            print(
                "[BACKUP] No se encontró la base de datos principal. Se omite el backup."
            )
            return

        fecha = datetime.now().strftime("%Y%m%d_%H%M%S")

        # Copiar base principal
        destino_main = os.path.join(
            BACKUP_REPO_PATH, f"gufigestion_principal_{fecha}.db"
        )
        shutil.copy2(DB_MAIN, destino_main)
        print(f"[BACKUP] Base principal copiada a: {destino_main}")

        # Copiar bases de clientes
        if os.path.exists(DB_FOLDER):
            for archivo in os.listdir(DB_FOLDER):
                if archivo.endswith(".db"):
                    origen = os.path.join(DB_FOLDER, archivo)
                    destino = os.path.join(
                        BACKUP_REPO_PATH, f"{archivo.replace('.db', '')}_{fecha}.db"
                    )
                    shutil.copy2(origen, destino)
                    print(f"[BACKUP] Base de cliente copiada a: {destino}")

        # Subir a GitHub
        subprocess.run(["git", "add", "."], cwd=BACKUP_REPO_PATH, check=True)
        subprocess.run(
            ["git", "commit", "-m", f"Backup automático {fecha}"],
            cwd=BACKUP_REPO_PATH,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "push", "origin", "main"],
            cwd=BACKUP_REPO_PATH,
            check=True,
            capture_output=True,
        )
        print("[BACKUP] Backup subido a GitHub correctamente.")
    except subprocess.CalledProcessError as e:
        print(f"[BACKUP] Error al subir a GitHub: {e}")
    except Exception as e:
        print(f"[BACKUP] Error inesperado: {e}")


def loop_backup():
    """Ejecuta el backup cada INTERVALO_HORAS horas."""
    while True:
        hacer_backup()
        time.sleep(INTERVALO_HORAS * 3600)


def iniciar_backup_automatico():
    """Inicia el hilo de backup en segundo plano."""
    hilo = threading.Thread(target=loop_backup, daemon=True)
    hilo.start()
    print("[BACKUP] Backup automático iniciado (cada 24 horas).")
