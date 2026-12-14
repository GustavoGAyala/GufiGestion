from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, session
from flask_login import login_required, current_user
from ..models import db, Usuario, Cliente, Producto, Movimiento, Puntaje, ProductoEliminado, ConfiguracionCliente
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import os
from functools import wraps
import random

core_bp = Blueprint('core', __name__)

# Rutas para obtener la sesión de DB del tenant actual
DB_FOLDER = os.path.join(os.path.dirname(__file__), '..', '..', 'instance', 'clientes')

def get_cliente_db_path(tenant_id):
    return os.path.join(DB_FOLDER, f'cliente_{tenant_id}.db')

def get_db_session():
    # Esta función se define en el contexto de la app, pero la replicamos aquí
    # para que el Blueprint pueda usarla. En una refactorización más profunda,
    # se podría importar desde un módulo de utilidades.
    from flask import current_app
    # ... (la lógica de get_tenant_id se mantiene igual)
    return db.session # Placeholder, se debe ajustar en la app real

def rol_requerido(*roles):
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated or current_user.rol not in roles:
                flash('No tenés permiso para acceder a esta sección.', 'error')
                return redirect(url_for('core.panel'))
            return f(*args, **kwargs)
        return decorated_function
    return decorator

# ... (Todas las rutas: /panel, /usuarios, /clientes, /vender, /productos, /juego, etc.)
# Se deben cambiar los 'url_for' para que apunten al Blueprint 'core' (ej: url_for('core.panel')).