from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user
from ..models import db

inventario_bp = Blueprint('inventario', __name__)

@inventario_bp.route('/')
@login_required
def dashboard():
    return render_template('inventario/dashboard.html')

@inventario_bp.route('/stock')
@login_required
def stock():
    # Lógica para mostrar stock
    return render_template('inventario/stock.html')

@inventario_bp.route('/proveedores')
@login_required
def proveedores():
    # Lógica para gestionar proveedores
    return render_template('inventario/proveedores.html')