import os
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, session
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from .models import db, Usuario, Cliente, Producto, Movimiento, Puntaje, ProductoEliminado, ConfiguracionCliente
from functools import wraps
import random

login_manager = LoginManager()

DB_FOLDER = os.path.join(os.path.dirname(__file__), '..', 'instance', 'clientes')

@login_manager.user_loader
def load_user(user_id):
    return Usuario.query.get(int(user_id))

def create_app():
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object('config.Config')

    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(app.instance_path, 'gufigestion.db')
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {'pool_pre_ping': True}

    db.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = 'core.login' # Apunta al Blueprint core
    login_manager.login_message = 'Tenés que iniciar sesión para entrar.'

    os.makedirs(DB_FOLDER, exist_ok=True)

    # --- Registrar Blueprints (Módulos) ---
    from .core.routes import core_bp
    app.register_blueprint(core_bp)

    # Lógica para determinar el plan del cliente.
    # Por ahora, simulamos que si el usuario es 'cliente' tiene plan Pro.
    # En el futuro, esto se leerá de la base de datos (ConfiguracionCliente.plan).
    plan_del_cliente = 'pro' # O 'basico'
    
    if plan_del_cliente == 'pro':
        from .inventario.routes import inventario_bp
        app.register_blueprint(inventario_bp, url_prefix='/inventario')

    # --- Crear tablas, usuarios por defecto y datos de prueba ---
    with app.app_context():
        db.create_all()
        # ... (El resto del código de inicialización se mantiene igual)
        # (La lógica de creación de usuarios y datos de prueba va aquí)

        # Backup automático
        try:
            from backup_automatico import iniciar_backup_automatico
            iniciar_backup_automatico()
        except Exception as e:
            print(f"[BACKUP] No se pudo iniciar el backup automático: {e}")

    return app