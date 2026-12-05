import os
import time
import json
import urllib.parse
from datetime import datetime, date
from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    session,
    send_file,
    jsonify,
)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func, case, or_
from sqlalchemy.orm import joinedload

app = Flask(__name__)

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///sumix.db'
app.config['SECRET_KEY'] = 'tu_clave_secreta'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

from compras import compras_bp
app.register_blueprint(compras_bp)

# -----------------------------------------------------------------#
# CONFIGURACIÓN DE CORTE Y CUADRE DE CAJA / CAPITAL
# -----------------------------------------------------------------#
FECHA_CORTE_MOV_CAPITAL_CRISTIAN = datetime(2026, 11, 29, 0, 0, 0)
EFECTIVO_OBJETIVO_CRISTIAN = 112945.0
TRANSF_OBJETIVO_CRISTIAN = 100000.0

# -----------------------------------------------------------------#
# MODELOS DE BASE DE DATOS
# -----------------------------------------------------------------#
# ==========================================
# MODELOS PARA MÓDULO BALANCE Y PATRIMONIO
# ==========================================
class HistorialPerdida(db.Model):
    __tablename__ = 'historial_perdidas'
    id = db.Column(db.Integer, primary_key=True)
    producto_id = db.Column(db.Integer, db.ForeignKey('productos.id'), nullable=True)
    producto_nombre = db.Column(db.String(100), nullable=False)
    propietario_id = db.Column(db.Integer, db.ForeignKey('propietarios.id'), nullable=True)
    concepto = db.Column(db.String(100), nullable=False)  # Ej: "Merma", "Consumo interno"
    cantidad = db.Column(db.Float, nullable=False)
    precio_costo = db.Column(db.Float, nullable=False)
    monto_perdida = db.Column(db.Float, nullable=False)  # cantidad * precio_costo
    fecha = db.Column(db.DateTime, default=datetime.now)

    producto = db.relationship('Producto', backref='perdidas')
    propietario = db.relationship('Propietario', backref='perdidas')


class PrestamoTercero(db.Model):
    """Registro de dinero del negocio prestado a personas externas."""
    __tablename__ = 'prestamos_terceros'
    id = db.Column(db.Integer, primary_key=True)
    propietario_id = db.Column(db.Integer, db.ForeignKey('propietarios.id'), nullable=False)
    deudor_nombre = db.Column(db.String(100), nullable=False)
    monto = db.Column(db.Float, nullable=False)
    saldo_pendiente = db.Column(db.Float, nullable=False)
    metodo_pago = db.Column(db.String(20), default='EFECTIVO')  # 'EFECTIVO' o 'TRANSFERENCIA'
    concepto = db.Column(db.String(255), nullable=True)
    fecha = db.Column(db.DateTime, default=datetime.now)
    estado = db.Column(db.String(20), default='PENDIENTE')

    propietario = db.relationship('Propietario', backref=db.backref('prestamos', lazy=True))


class CuentaPorPagar(db.Model):
    __tablename__ = 'cuentas_por_pagar'
    id = db.Column(db.Integer, primary_key=True)
    proveedor_id = db.Column(db.Integer, db.ForeignKey('proveedores.id'))
    producto_id = db.Column(db.Integer, db.ForeignKey('productos.id'))
    cantidad = db.Column(db.Integer, default=1)
    monto_total = db.Column(db.Float, nullable=False)
    monto_pendiente = db.Column(db.Float, nullable=False)
    fecha = db.Column(db.DateTime, default=datetime.utcnow)
    estado = db.Column(db.String(20), default='pendiente')

    proveedor = db.relationship('Proveedor', backref='cuentas_por_pagar')
    producto = db.relationship('Producto', backref='cuentas_por_pagar')


class MovimientoCapital(db.Model):
    """Inyecciones, retiros, cobros de deudas y devoluciones de préstamos."""
    __tablename__ = 'movimientos_capital'
    id = db.Column(db.Integer, primary_key=True)
    propietario_id = db.Column(db.Integer, db.ForeignKey('propietarios.id'), nullable=False)
    tipo = db.Column(db.String(30), nullable=False)  # 'INYECCION', 'RETIRO', 'COBRO_DEUDA', 'DEVOLUCION_PRESTAMO'
    monto = db.Column(db.Float, nullable=False)
    metodo_pago = db.Column(db.String(20), default='EFECTIVO')  # 'EFECTIVO' o 'TRANSFERENCIA'
    concepto = db.Column(db.String(255), nullable=True)
    fecha = db.Column(db.DateTime, default=datetime.now)

    propietario = db.relationship('Propietario', backref=db.backref('movimientos_capital', lazy=True))


class SnapshotBalanceDiario(db.Model):
    """Registro histórico del balance patrimonio al cierre del día."""
    __tablename__ = 'snapshots_balance_diario'
    id = db.Column(db.Integer, primary_key=True)
    fecha = db.Column(db.Date, nullable=False)
    propietario_nombre = db.Column(db.String(100), nullable=False)
    efectivo = db.Column(db.Float, default=0.0)
    transferencia = db.Column(db.Float, default=0.0)
    inventario_costo = db.Column(db.Float, default=0.0)
    deudas_por_cobrar = db.Column(db.Float, default=0.0)
    prestamos_otorgados = db.Column(db.Float, default=0.0)
    inyecciones = db.Column(db.Float, default=0.0)
    retiros = db.Column(db.Float, default=0.0)
    patrimonio_total = db.Column(db.Float, default=0.0)


class Compra(db.Model):
    __tablename__ = 'compra'
    id = db.Column(db.Integer, primary_key=True)
    fecha = db.Column(db.DateTime, default=datetime.now)
    efectivo_inicial = db.Column(db.Float, default=0.0)
    total_compra = db.Column(db.Float, default=0.0)
    total_confirmado = db.Column(db.Float, default=0.0)
    efectivo_restante = db.Column(db.Float, default=0.0)
    estado = db.Column(db.String(20), default='PLANIFICADA')

    propietario_id = db.Column(db.Integer, db.ForeignKey('propietarios.id'), nullable=True)
    metodo_pago = db.Column(db.String(20), default='EFECTIVO')

    items = db.relationship('ItemCompra', backref='compra', lazy=True)
    propietario = db.relationship('Propietario', backref='compras')


class ItemCompra(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    compra_id = db.Column(db.Integer, db.ForeignKey('compra.id'), nullable=False)
    nombre = db.Column(db.String(100), nullable=False)
    proveedor = db.Column(db.String(100), nullable=True)
    cantidad = db.Column(db.Float, nullable=False)
    precio = db.Column(db.Float, nullable=False)
    subtotal = db.Column(db.Float, nullable=False)
    estado = db.Column(db.String(20), default='PENDIENTE')
    confirmado_en = db.Column(db.DateTime, nullable=True)


class Almacen(db.Model):
    __tablename__ = 'almacenes'
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False, unique=True)
    ubicacion = db.Column(db.String(150), nullable=True)
    es_area_venta = db.Column(db.Boolean, default=False)

    stocks = db.relationship('StockAlmacen', backref='almacen', cascade="all, delete-orphan", lazy=True)


class Proveedor(db.Model):
    __tablename__ = 'proveedores'
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False, unique=True)
    telefono = db.Column(db.String(30), nullable=True)
    contacto = db.Column(db.String(100), nullable=True)


class Propietario(db.Model):
    __tablename__ = 'propietarios'
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False, unique=True)
    descripcion = db.Column(db.String(200))

    productos = db.relationship('Producto', backref='propietario', lazy=True)


class StockAlmacen(db.Model):
    __tablename__ = 'stock_almacen'
    id = db.Column(db.Integer, primary_key=True)
    producto_id = db.Column(db.Integer, db.ForeignKey('productos.id'), nullable=False)
    almacen_id = db.Column(db.Integer, db.ForeignKey('almacenes.id'), nullable=False)
    cantidad = db.Column(db.Float, default=0.0)


class Producto(db.Model):
    __tablename__ = 'productos'
    id = db.Column(db.Integer, primary_key=True)
    codigo = db.Column(db.String(50), nullable=True)
    nombre = db.Column(db.String(100), nullable=False)
    categoria = db.Column(db.String(80), nullable=True, default='General')
    descripcion = db.Column(db.Text, nullable=True)
    imagen = db.Column(db.String(255), nullable=True)
    unidad_medida = db.Column(db.String(20), default='unidad')
    propietario_id = db.Column(db.Integer, db.ForeignKey('propietarios.id'), nullable=True)

    precio_costo = db.Column(db.Float, default=0.0)
    precio_venta = db.Column(db.Float, default=0.0)

    fecha_vencimiento = db.Column(db.Date, nullable=True)

    proveedor_id = db.Column(db.Integer, db.ForeignKey('proveedores.id'), nullable=True)
    proveedor = db.relationship('Proveedor', backref=db.backref('productos', lazy=True))

    estado_pago = db.Column(db.String(20), default="Pagado")
    monto_pendiente = db.Column(db.Float, default=0.0)
    fecha_creacion = db.Column(db.DateTime, default=datetime.utcnow)

    activo = db.Column(db.Boolean, default=True)

    stocks = db.relationship('StockAlmacen', backref='producto', cascade="all, delete-orphan", lazy=True)

    @property
    def cantidad_total(self):
        return sum(s.cantidad for s in self.stocks)

    @property
    def stock_venta(self):
        for s in self.stocks:
            if s.almacen and s.almacen.es_area_venta:
                return s.cantidad
        return 0.0


class Usuario(db.Model):
    __tablename__ = 'usuarios'

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    nombre = db.Column(db.String(100), nullable=False)
    rol = db.Column(db.String(50), nullable=False)

    almacen_id = db.Column(db.Integer, db.ForeignKey('almacenes.id'), nullable=True)
    almacen = db.relationship('Almacen', backref='usuarios')


class CierreDia(db.Model):
    __tablename__ = 'cierres_dia'
    id = db.Column(db.Integer, primary_key=True)
    fecha = db.Column(db.DateTime, default=datetime.utcnow)
    usuario_id = db.Column(db.Integer, db.ForeignKey('usuarios.id'), nullable=True)
    usuario_nombre = db.Column(db.String(100), nullable=False)
    total_esperado = db.Column(db.Float, default=0.0)
    efectivo_caja = db.Column(db.Float, default=0.0)
    total_transferencias = db.Column(db.Float, default=0.0)
    total_deudas = db.Column(db.Float, default=0.0)
    diferencia = db.Column(db.Float, default=0.0)
    observaciones = db.Column(db.Text, nullable=True)
    detalles = db.relationship('DetalleCierre', backref='cierre', lazy=True)
    deudas = db.relationship('DeudaCierre', backref='cierre', lazy=True)
    usuario = db.relationship('Usuario', backref='cierres_dia')


class DeudaCierre(db.Model):
    __tablename__ = 'deudas_cierre'
    id = db.Column(db.Integer, primary_key=True)
    cierre_id = db.Column(db.Integer, db.ForeignKey('cierres_dia.id'), nullable=True)
    producto_id = db.Column(db.Integer, db.ForeignKey('productos.id'), nullable=True)
    producto_nombre = db.Column(db.String(100), nullable=True)
    concepto = db.Column(db.String(150), nullable=False)
    cantidad = db.Column(db.Float, default=1.0)
    subtotal = db.Column(db.Float, default=0.0)
    estado = db.Column(db.String(20), default='pendiente')
    fecha = db.Column(db.DateTime, default=datetime.now)
    producto = db.relationship('Producto', backref='deudas_cierre')


class DetalleCierre(db.Model):
    __tablename__ = 'detalles_cierre'

    id = db.Column(db.Integer, primary_key=True)
    cierre_id = db.Column(db.Integer, db.ForeignKey('cierres_dia.id'), nullable=False)
    producto_id = db.Column(db.Integer, db.ForeignKey('productos.id'), nullable=True)

    nombre_producto = db.Column(db.String(100), nullable=False)
    propietario_nombre = db.Column(db.String(100), nullable=True)

    precio_costo = db.Column(db.Float, default=0.0)
    propietario_id = db.Column(db.Integer, nullable=True)
    proveedor_id = db.Column(db.Integer, nullable=True)

    precio_venta = db.Column(db.Float, default=0.0)
    stock_inicial = db.Column(db.Float, default=0.0)
    entradas = db.Column(db.Float, default=0.0)
    stock_final = db.Column(db.Float, default=0.0)
    vendidos = db.Column(db.Float, default=0.0)
    subtotal = db.Column(db.Float, default=0.0)

    producto = db.relationship('Producto', backref='detalles_cierre')


class TipoOperacion(db.Model):
    __tablename__ = 'tipos_operacion'
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(50), nullable=False)
    codigo = db.Column(db.String(20), unique=True, nullable=False)

    requiere_origen = db.Column(db.Boolean, default=True)
    requiere_destino = db.Column(db.Boolean, default=True)

    conceptos = db.relationship('ConceptoMovimiento', backref='tipo', cascade='all, delete-orphan', lazy=True)


class ConceptoMovimiento(db.Model):
    __tablename__ = 'conceptos_movimiento'
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False)
    tipo_id = db.Column(db.Integer, db.ForeignKey('tipos_operacion.id'), nullable=False)


class HistorialPago(db.Model):
    __tablename__ = 'historial_pagos'
    id = db.Column(db.Integer, primary_key=True)
    producto_nombre = db.Column(db.String(100), nullable=False)
    proveedor_nombre = db.Column(db.String(100), nullable=True)
    monto_pagado = db.Column(db.Float, nullable=False)
    fecha_pago = db.Column(db.DateTime, default=datetime.utcnow)


class MovimientoStock(db.Model):
    __tablename__ = 'movimientos_stock'
    id = db.Column(db.Integer, primary_key=True)
    producto_id = db.Column(db.Integer, db.ForeignKey('productos.id'), nullable=False)
    tipo_operacion_id = db.Column(db.Integer, db.ForeignKey('tipos_operacion.id'), nullable=False)
    concepto_id = db.Column(db.Integer, db.ForeignKey('conceptos_movimiento.id'), nullable=True)
    almacen_origen_id = db.Column(db.Integer, db.ForeignKey('almacenes.id'), nullable=True)
    almacen_destino_id = db.Column(db.Integer, db.ForeignKey('almacenes.id'), nullable=True)
    cantidad = db.Column(db.Float, nullable=False)
    usuario_id = db.Column(db.Integer, db.ForeignKey('usuarios.id'), nullable=True)
    fecha = db.Column(db.DateTime, default=datetime.now)

    producto = db.relationship('Producto', backref='movimientos_stock')
    tipo_operacion = db.relationship('TipoOperacion', backref='movimientos_stock')
    concepto = db.relationship('ConceptoMovimiento', backref='movimientos_stock')
    almacen_origen = db.relationship('Almacen', foreign_keys=[almacen_origen_id], backref='movimientos_salida')
    almacen_destino = db.relationship('Almacen', foreign_keys=[almacen_destino_id], backref='movimientos_entrada')
    usuario = db.relationship('Usuario', backref='movimientos_stock')



# -----------------------------------------------------------------#
# CONTROL DE RUTAS Y NAVEGACIÓN
# -----------------------------------------------------------------#

def obtener_stock_total(producto):
    """Calcula el stock total de un producto considerando si 'stocks' es una lista/relación o un valor entero."""
    if hasattr(producto, 'stocks'):
        if isinstance(producto.stocks, (list, tuple)) or hasattr(producto.stocks, '__iter__'):
            return sum(getattr(s, 'cantidad', getattr(s, 'stock', 0)) for s in producto.stocks)
        return producto.stocks or 0
    return getattr(producto, 'stock', 0)


def _es_cristian(prop):
    return "CRISTIAN" in ((getattr(prop, "nombre", None) or "").upper())


def _efectivo_cierre_propietario(cierre, prop_id, session_db):
    """Distribuye el efectivo real del cierre según la participación de venta bruta del propietario."""
    detalles = getattr(cierre, "detalles", None) or []
    total_bruto = sum(float(d.subtotal or 0.0) for d in detalles)
    if total_bruto <= 0:
        return 0.0

    subtotal_prop = 0.0
    for d in detalles:
        d_prop_id = getattr(d, "propietario_id", None)
        if not d_prop_id and d.producto_id:
            prod = session_db.get(Producto, d.producto_id)
            d_prop_id = prod.propietario_id if prod else None
        if d_prop_id == prop_id:
            subtotal_prop += float(d.subtotal or 0.0)

    if subtotal_prop <= 0:
        return 0.0

    proporcion = subtotal_prop / total_bruto
    efectivo_real_cierre = float(cierre.efectivo_caja or 0.0)
    if efectivo_real_cierre <= 0 and float(cierre.total_esperado or 0.0) > 0:
        efectivo_real_cierre = float(cierre.total_esperado or 0.0)

    return efectivo_real_cierre * proporcion


def _ajuste_efectivo_movimientos_stock(prop_id, session_db):
    movimientos = (
        session_db.query(MovimientoStock)
        .join(Producto, MovimientoStock.producto_id == Producto.id)
        .outerjoin(TipoOperacion, MovimientoStock.tipo_operacion_id == TipoOperacion.id)
        .outerjoin(ConceptoMovimiento, MovimientoStock.concepto_id == ConceptoMovimiento.id)
        .filter(Producto.propietario_id == prop_id)
        .all()
    )

    ajuste = 0.0
    for m in movimientos:
        cant = float(m.cantidad or 0.0)
        if cant <= 0 or not m.producto:
            continue

        costo_unit = float(m.producto.precio_costo or 0.0)
        venta_unit = float(m.producto.precio_venta or 0.0)

        tipo_nom = (m.tipo_operacion.nombre if m.tipo_operacion else "").strip().lower()
        tipo_cod = (m.tipo_operacion.codigo if m.tipo_operacion else "").strip().lower()
        conc_nom = (m.concepto.nombre if m.concepto else "").strip().lower()

        if (
            "compra" in conc_nom
            or "entrada compra" in tipo_nom
            or tipo_cod.startswith("entrada")
        ):
            ajuste -= cant * costo_unit
        elif "venta interna" in conc_nom:
            ajuste += cant * venta_unit

    return ajuste


def _resolver_propietario_deuda(deuda, session_db):
    if getattr(deuda, "producto_id", None) and deuda.producto_id > 0:
        prod = session_db.get(Producto, deuda.producto_id)
        if prod and prod.propietario_id:
            return prod.propietario_id
    if getattr(deuda, "producto_nombre", None):
        prod = (
            session_db.query(Producto)
            .filter(Producto.nombre.ilike(deuda.producto_nombre.strip()))
            .first()
        )
        if prod and prod.propietario_id:
            return prod.propietario_id
    prop_cristian = (
        session_db.query(Propietario)
        .filter(Propietario.nombre.ilike("%cristian%"))
        .first()
    )
    return prop_cristian.id if prop_cristian else None


def _calcular_deudas_por_cobrar_propietario(prop, session_db):
    if not _es_cristian(prop):
        return 0.0

    sess = session_db or db.session
    filas_deudas = sess.execute(
        db.text(
            "SELECT subtotal, estado FROM deudas_cierre WHERE LOWER(COALESCE(estado, '')) = 'pendiente'"
        )
    ).mappings().all()

    deudas_cobrar = 0.0
    for row in filas_deudas:
        if str(row.get('estado', '')).lower() == 'pagado':
            continue
        monto_d = float(row.get('subtotal') or 0.0)
        if monto_d > 0:
            deudas_cobrar += monto_d

    return deudas_cobrar

def _calcular_saldos_base_propietario(prop, session_db):
    """Calcula saldos sin aplicar el anclaje fijo del día de corte para Cristian."""
    prestamos = (
        session_db.query(PrestamoTercero)
        .filter(
            PrestamoTercero.propietario_id == prop.id,
            func.upper(func.trim(PrestamoTercero.estado)) == "PENDIENTE",
        )
        .all()
    )

    prestamos_efectivo = sum(
        float(p.saldo_pendiente or 0.0)
        for p in prestamos
        if not getattr(p, "metodo_pago", None) or p.metodo_pago == "EFECTIVO"
    )
    prestamos_transf = sum(
        float(p.saldo_pendiente or 0.0)
        for p in prestamos
        if getattr(p, "metodo_pago", None) == "TRANSFERENCIA"
    )

    es_cristian = _es_cristian(prop)
    movs = session_db.query(MovimientoCapital).filter_by(propietario_id=prop.id).all()

    def _sumar_mov(tipos, metodo_esperado, aplicar_corte_iny_ret=False):
        total = 0.0
        for m in movs:
            tipo_m = (m.tipo or "").upper()
            if tipo_m not in tipos:
                continue
            if aplicar_corte_iny_ret and es_cristian and tipo_m in ("INYECCION", "RETIRO"):
                fecha_m = getattr(m, "fecha", None)
                if fecha_m and fecha_m < FECHA_CORTE_MOV_CAPITAL_CRISTIAN:
                    continue
            metodo = (getattr(m, "metodo_pago", None) or "EFECTIVO").upper()
            if metodo == metodo_esperado:
                total += float(m.monto or 0.0)
        return total

    inyecciones_efectivo = _sumar_mov({"INYECCION"}, "EFECTIVO", aplicar_corte_iny_ret=True)
    retiros_efectivo = _sumar_mov({"RETIRO"}, "EFECTIVO", aplicar_corte_iny_ret=True)
    cobros_deudas_efectivo = _sumar_mov({"COBRO_DEUDA"}, "EFECTIVO")
    devoluciones_prest_efectivo = _sumar_mov({"DEVOLUCION_PRESTAMO"}, "EFECTIVO")

    inyecciones_transf = _sumar_mov({"INYECCION"}, "TRANSFERENCIA", aplicar_corte_iny_ret=True)
    retiros_transf = _sumar_mov({"RETIRO"}, "TRANSFERENCIA", aplicar_corte_iny_ret=True)
    cobros_deudas_transf = _sumar_mov({"COBRO_DEUDA"}, "TRANSFERENCIA")
    devoluciones_prest_transf = _sumar_mov({"DEVOLUCION_PRESTAMO"}, "TRANSFERENCIA")

    compras_socio = (
        session_db.query(Compra).filter_by(propietario_id=prop.id).all()
        if "Compra" in globals()
        else []
    )

    def _monto_confirmado_compra(c):
        items = getattr(c, "items", None) or []
        con_estado = [i for i in items if getattr(i, "estado", None)]
        if con_estado:
            return sum(
                float(i.subtotal or 0.0)
                for i in items
                if (getattr(i, "estado", None) or "").upper() == "CONFIRMADO"
            )
        total_conf = getattr(c, "total_confirmado", None)
        if total_conf is not None and float(total_conf or 0.0) > 0:
            return float(total_conf)
        estado_c = (getattr(c, "estado", None) or "").upper()
        if estado_c == "PLANIFICADA":
            return 0.0
        return float(c.total_compra or 0.0)

    compras_efectivo = sum(
        _monto_confirmado_compra(c)
        for c in compras_socio
        if getattr(c, "metodo_pago", None) == "EFECTIVO"
        or not getattr(c, "metodo_pago", None)
    )
    compras_transf = sum(
        _monto_confirmado_compra(c)
        for c in compras_socio
        if getattr(c, "metodo_pago", None) == "TRANSFERENCIA"
    )

    efectivo_acumulado = 0.0
    transferencias_cierres = 0.0

    if "CierreDia" in globals():
        cierres = session_db.query(CierreDia).all()
        for c in cierres:
            efectivo_acumulado += _efectivo_cierre_propietario(c, prop.id, session_db)
            if es_cristian and getattr(c, "total_transferencias", None):
                transferencias_cierres += float(c.total_transferencias or 0.0)

    ajuste_movimientos = _ajuste_efectivo_movimientos_stock(prop.id, session_db)

    efectivo_raw = (
        efectivo_acumulado
        + inyecciones_efectivo
        - retiros_efectivo
        + cobros_deudas_efectivo
        - prestamos_efectivo
        - compras_efectivo
        + ajuste_movimientos
    )
    transf_raw = (
        transferencias_cierres
        + inyecciones_transf
        - retiros_transf
        + cobros_deudas_transf
        - prestamos_transf
        - compras_transf
    )

    return {
        "efectivo_raw": efectivo_raw,
        "transf_raw": transf_raw,
        "efectivo": max(0.0, efectivo_raw),
        "transferencia": max(0.0, transf_raw),
        "prestamos_efectivo": prestamos_efectivo,
        "prestamos_transf": prestamos_transf,
        "total_prestamos": prestamos_efectivo + prestamos_transf,
        "inyecciones_efectivo": inyecciones_efectivo,
        "retiros_efectivo": retiros_efectivo,
        "inyecciones_transf": inyecciones_transf,
        "retiros_transf": retiros_transf,
        "total_inyecciones": inyecciones_efectivo + inyecciones_transf,
        "total_retiros": retiros_efectivo + retiros_transf,
    }


CORTE_PRESTAMO_ID_CRISTIAN = 10
CORTE_CIERRE_ID_CRISTIAN = 75
DEUDAS_COBRAR_CORTE_CRISTIAN = 33680.0  # Saldo de deudas_cierre al iniciar este tramo limpio


def calcular_saldos_propietario(prop, session_db=None):
    sess = session_db or db.session
    base = _calcular_saldos_base_propietario(prop, sess)

    if not _es_cristian(prop):
        return {
            "efectivo": base["efectivo"],
            "transferencia": base["transferencia"],
            "prestamos_efectivo": base["prestamos_efectivo"],
            "prestamos_transf": base["prestamos_transf"],
            "total_prestamos": base["total_prestamos"],
            "inyecciones_efectivo": base["inyecciones_efectivo"],
            "retiros_efectivo": base["retiros_efectivo"],
            "inyecciones_transf": base["inyecciones_transf"],
            "retiros_transf": base["retiros_transf"],
            "total_inyecciones": base["total_inyecciones"],
            "total_retiros": base["total_retiros"],
        }

    # Cierres nuevos posteriores al corte ID 75
    cierres_nuevos = (
        sess.query(CierreDia)
        .filter(CierreDia.id > CORTE_CIERRE_ID_CRISTIAN)
        .all()
    ) if "CierreDia" in globals() else []

    efectivo_cierres_nuevos = 0.0
    transf_cierres_nuevos = 0.0
    for c in cierres_nuevos:
        efectivo_cierres_nuevos += _efectivo_cierre_propietario(c, prop.id, sess)
        if getattr(c, "total_transferencias", None):
            transf_cierres_nuevos += float(c.total_transferencias or 0.0)

    # Deudas por cobrar actuales desde deudas_cierre
    deudas_actuales = _calcular_deudas_por_cobrar_propietario(prop, sess)
    cobrado_deudas_post_corte = max(0.0, DEUDAS_COBRAR_CORTE_CRISTIAN - deudas_actuales)

    # Movimientos de capital reales (sin cobros de fiados ni devoluciones duplicadas de préstamos)
    movs = sess.query(MovimientoCapital).filter_by(propietario_id=prop.id).all()

    # Préstamos pendientes nuevos (posteriores al corte ID 10)
    prestamos_pend = (
        sess.query(PrestamoTercero)
        .filter(
            PrestamoTercero.propietario_id == prop.id,
            func.upper(func.trim(PrestamoTercero.estado)) == "PENDIENTE",
        )
        .all()
    )

    def _sum_mov(tipos, metodo_esperado):
        total = 0.0
        for m in movs:
            if (m.tipo or "").upper() not in tipos:
                continue
            metodo = (getattr(m, "metodo_pago", None) or "EFECTIVO").upper()
            if metodo == metodo_esperado:
                total += float(m.monto or 0.0)
        return total

    def _sum_prestamos_nuevos(metodo_esperado):
        total = 0.0
        for p in prestamos_pend:
            if (p.id or 0) <= CORTE_PRESTAMO_ID_CRISTIAN:
                continue
            metodo = (getattr(p, "metodo_pago", None) or "EFECTIVO").upper()
            if metodo == metodo_esperado:
                total += float(p.saldo_pendiente or 0.0)
        return total

    delta_ef = (
        efectivo_cierres_nuevos
        + cobrado_deudas_post_corte
        + _sum_mov({"INYECCION"}, "EFECTIVO")
        - _sum_mov({"RETIRO"}, "EFECTIVO")
        - _sum_prestamos_nuevos("EFECTIVO")
    )
    delta_tr = (
        transf_cierres_nuevos
        + _sum_mov({"INYECCION"}, "TRANSFERENCIA")
        - _sum_mov({"RETIRO"}, "TRANSFERENCIA")
        - _sum_prestamos_nuevos("TRANSFERENCIA")
    )

    efectivo_liquido = max(0.0, EFECTIVO_OBJETIVO_CRISTIAN + delta_ef)
    transferencias_acumuladas = max(0.0, TRANSF_OBJETIVO_CRISTIAN + delta_tr)

    return {
        "efectivo": efectivo_liquido,
        "transferencia": transferencias_acumuladas,
        "prestamos_efectivo": base["prestamos_efectivo"],
        "prestamos_transf": base["prestamos_transf"],
        "total_prestamos": base["total_prestamos"],
        "inyecciones_efectivo": base["inyecciones_efectivo"],
        "retiros_efectivo": base["retiros_efectivo"],
        "inyecciones_transf": base["inyecciones_transf"],
        "retiros_transf": base["retiros_transf"],
        "total_inyecciones": base["total_inyecciones"],
        "total_retiros": base["total_retiros"],
    }
def _construir_balance_propietario(prop, session_db=None):
    sess = session_db or db.session
    productos_prop = sess.query(Producto).filter_by(propietario_id=prop.id).all()
    inventario_costo = sum(
        (obtener_stock_total(p) * (p.precio_costo or 0.0))
        for p in productos_prop
    )
    deudas_cobrar = _calcular_deudas_por_cobrar_propietario(prop, sess)
    
    saldos = calcular_saldos_propietario(prop, session_db=sess)

    efectivo_liquido = saldos['efectivo']
    transferencias_acumuladas = saldos['transferencia']
    total_prestamos = saldos['total_prestamos']
    total_inyecciones = saldos['total_inyecciones']
    total_retiros = saldos['total_retiros']

    patrimonio_total = (
        efectivo_liquido
        + transferencias_acumuladas
        + inventario_costo
        + deudas_cobrar
        + total_prestamos
    )

    return {
        'propietario': prop,
        'efectivo': efectivo_liquido,
        'transferencia': transferencias_acumuladas,
        'inventario_costo': inventario_costo,
        'deudas_por_cobrar': deudas_cobrar,
        'prestamos': total_prestamos,
        'inyecciones': total_inyecciones,
        'retiros': total_retiros,
        'patrimonio_total': patrimonio_total,
    }


# ==========================================
# RUTAS PARA EL MÓDULO DE BALANCE Y PATRIMONIO
# ==========================================
@app.route('/admin/exportar-catalogo-json')
def exportar_catalogo_json():
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    try:
        productos = (
            Producto.query
            .options(joinedload(Producto.stocks))
            .filter(or_(Producto.activo == True, Producto.activo.is_(None)))
            .order_by(Producto.nombre.asc())
            .all()
        )

        catalogo = []
        for p in productos:
            stock_total = float(p.cantidad_total or 0.0)
            categoria = (p.categoria or "General").strip()
            descripcion = (p.descripcion or "").strip()
            imagen = (p.imagen or "").strip()

            catalogo.append({
                "id": p.id,
                "nombre": p.nombre,
                "categoria": categoria,
                "precio": float(p.precio_venta or 0.0),
                "stock": stock_total,
                "descripcion": descripcion,
                "imagen": imagen
            })

        json_bytes = json.dumps(catalogo, ensure_ascii=False, indent=2).encode('utf-8')
        ruta_temporal = os.path.join(app.root_path, 'productos_export.json')
        with open(ruta_temporal, 'wb') as f:
            f.write(json_bytes)

        return send_file(
            ruta_temporal,
            mimetype='application/json',
            as_attachment=True,
            download_name='productos.json'
        )
    except Exception as e:
        flash(f"Error al generar el JSON del catálogo: {str(e)}", "error")
        return redirect(url_for('vista_admin'))
    
@app.route('/admin/balance')
def vista_balance():
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    propietarios = Propietario.query.all()
    balance_propietarios = [
        _construir_balance_propietario(prop, session_db=db.session)
        for prop in propietarios
    ]

    snapshots = SnapshotBalanceDiario.query.order_by(SnapshotBalanceDiario.fecha.desc()).limit(30).all()

    prestamos = PrestamoTercero.query.options(joinedload(PrestamoTercero.propietario)).filter(
        func.upper(func.trim(PrestamoTercero.estado)) == 'PENDIENTE'
    ).all()
    return render_template(
        'admin_balance.html',
        balance_propietarios=balance_propietarios,
        snapshots=snapshots,
        prestamos=prestamos,
        propietarios=propietarios
    )


@app.route('/admin/balance/guardar-snapshot', methods=['POST'])
def guardar_snapshot_diario():
    if 'user' not in session or session.get('rol') != 'admin':
        return jsonify({'success': False, 'message': 'No autorizado'}), 403

    try:
        hoy = date.today()
        propietarios = Propietario.query.all()

        for prop in propietarios:
            SnapshotBalanceDiario.query.filter_by(
                fecha=hoy, propietario_nombre=prop.nombre
            ).delete()

            bal = _construir_balance_propietario(prop, session_db=db.session)

            snap = SnapshotBalanceDiario(
                fecha=hoy,
                propietario_nombre=prop.nombre,
                efectivo=bal['efectivo'],
                transferencia=bal['transferencia'],
                inventario_costo=bal['inventario_costo'],
                deudas_por_cobrar=bal['deudas_por_cobrar'],
                prestamos_otorgados=bal['prestamos'],
                inyecciones=bal['inyecciones'],
                retiros=bal['retiros'],
                patrimonio_total=bal['patrimonio_total'],
            )
            db.session.add(snap)

        db.session.commit()
        return jsonify({'success': True, 'message': 'Snapshot congelado en el historial.'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500


@app.route('/admin/balance/movimiento', methods=['POST'])
def registrar_movimiento_capital():
    if 'user' not in session or session.get('rol') != 'admin':
        return jsonify({'success': False, 'message': 'No autorizado'}), 403

    data = request.json or {}
    try:
        tipo = str(data.get('tipo', '')).upper()
        if tipo not in ('INYECCION', 'RETIRO'):
            return jsonify({'success': False, 'message': 'Tipo de movimiento no válido'}), 400

        monto = float(data['monto'])
        if monto <= 0:
            return jsonify({'success': False, 'message': 'El monto debe ser mayor a 0'}), 400

        metodo = str(data.get('metodo_pago', 'EFECTIVO')).upper()
        if metodo not in ('EFECTIVO', 'TRANSFERENCIA'):
            metodo = 'EFECTIVO'

        nuevo_mov = MovimientoCapital(
            propietario_id=int(data['propietario_id']),
            tipo=tipo,
            monto=monto,
            metodo_pago=metodo,
            concepto=data.get('concepto', '')
        )
        db.session.add(nuevo_mov)
        db.session.commit()
        return jsonify({'success': True, 'message': 'Movimiento registrado correctamente'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500


@app.route('/admin/balance/prestamo', methods=['POST'])
def registrar_prestamo():
    if 'user' not in session or session.get('rol') != 'admin':
        return jsonify({'success': False, 'message': 'No autorizado'}), 403

    data = request.json or {}
    try:
        monto = float(data['monto'])
        if monto <= 0:
            return jsonify({'success': False, 'message': 'El monto debe ser mayor a 0'}), 400

        metodo = str(data.get('metodo_pago', 'EFECTIVO')).upper()
        if metodo not in ('EFECTIVO', 'TRANSFERENCIA'):
            metodo = 'EFECTIVO'

        nuevo_prestamo = PrestamoTercero(
            propietario_id=int(data['propietario_id']),
            deudor_nombre=data['deudor_nombre'],
            monto=monto,
            saldo_pendiente=monto,
            metodo_pago=metodo,
            concepto=data.get('concepto', '')
        )
        db.session.add(nuevo_prestamo)
        db.session.commit()
        return jsonify({'success': True, 'message': 'Préstamo registrado correctamente'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500


@app.route('/admin/balance/prestamo/pagar/<int:id>', methods=['POST'])
def pagar_prestamo_tercero(id):
    if 'user' not in session or session.get('rol') != 'admin':
        return jsonify({'success': False, 'message': 'No autorizado'}), 403

    prestamo = PrestamoTercero.query.get_or_404(id)
    data = request.json or {}

    monto_abono = float(data.get('monto', prestamo.saldo_pendiente))
    if monto_abono <= 0:
        return jsonify({'success': False, 'message': 'El monto debe ser mayor a 0'}), 400

    try:
        saldo_actual = float(prestamo.saldo_pendiente or 0.0)
        monto_efectivo_devuelto = min(monto_abono, saldo_actual)

        if monto_abono >= saldo_actual:
            prestamo.saldo_pendiente = 0.0
            prestamo.estado = 'PAGADO'
        else:
            prestamo.saldo_pendiente = round(saldo_actual - monto_abono, 2)

        if monto_efectivo_devuelto > 0:
            metodo = (prestamo.metodo_pago or 'EFECTIVO').upper()
            mov_devolucion = MovimientoCapital(
                propietario_id=prestamo.propietario_id,
                tipo='DEVOLUCION_PRESTAMO',
                monto=monto_efectivo_devuelto,
                metodo_pago=metodo if metodo in ('EFECTIVO', 'TRANSFERENCIA') else 'EFECTIVO',
                concepto=f"Devolución préstamo #{prestamo.id} - {prestamo.deudor_nombre}"
            )
            db.session.add(mov_devolucion)

        db.session.commit()
        return jsonify({'success': True, 'message': 'Préstamo amortizado y devuelto al fondo correctamente'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500


@app.context_processor
def inject_today():
    return {'hoy': date.today()}


@app.route('/pagar_cuenta/<int:id>', methods=['POST'])
def pagar_cuenta(id):
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    producto = Producto.query.get_or_404(id)

    if producto.estado_pago == 'Pendiente':
        nuevo_historial = HistorialPago(
            producto_nombre=producto.nombre,
            proveedor_nombre=producto.proveedor.nombre if producto.proveedor else 'Sin Proveedor',
            monto_pagado=producto.monto_pendiente
        )
        db.session.add(nuevo_historial)

        producto.estado_pago = 'Pagado'
        producto.monto_pendiente = 0.0

        db.session.commit()

    return redirect(url_for('cuentas_por_pagar'))


# -----------------------------------------------------------------#
# RUTAS DE DEUDAS Y FIADOS (ACCESIBLE PARA DEPENDIENTES Y ADMINS)
# -----------------------------------------------------------------#
@app.route('/deudas')
def vista_deudas():
    if 'user' not in session:
        return redirect(url_for('login'))

    productos = Producto.query.filter(or_(Producto.activo == True, Producto.activo.is_(None))).all()
    deudas_pendientes = DeudaCierre.query.filter_by(estado='pendiente').order_by(DeudaCierre.id.desc()).all()
    deudas_cobradas = DeudaCierre.query.filter_by(estado='pagado').order_by(DeudaCierre.id.desc()).limit(20).all()

    total_pendiente = sum(d.subtotal for d in deudas_pendientes if d.subtotal)

    return render_template(
        'deudas.html',
        productos=productos,
        deudas=deudas_pendientes,
        historial=deudas_cobradas,
        total_pendiente=total_pendiente
    )


@app.route('/api/deudas-dia-total', methods=['GET'])
def api_deudas_dia_total():
    if 'user' not in session:
        return jsonify({'success': False, 'message': 'No autorizado'}), 401

    hoy = date.today()
    deudas_pendientes = DeudaCierre.query.filter(
        DeudaCierre.estado == 'pendiente',
        func.date(DeudaCierre.fecha) == hoy
    ).all()

    total_deudas_dia = sum(d.subtotal for d in deudas_pendientes if d.subtotal)
    return jsonify({'success': True, 'total': total_deudas_dia})


@app.route('/deudas/nueva', methods=['POST'])
def guardar_deuda():
    if 'user' not in session:
        return redirect(url_for('login'))

    concepto = request.form.get('concepto', '').strip()
    producto_id = request.form.get('producto_id', type=int)
    cantidad = request.form.get('cantidad', type=float, default=1.0)
    fecha_recibida = request.form.get('fecha')

    if not concepto or cantidad <= 0:
        flash("Ingresa un concepto/deudor válido.", "danger")
        return redirect(url_for('vista_deudas'))

    prod_nombre = ""
    subtotal = 0.0

    if producto_id:
        prod = Producto.query.get(producto_id)
        if prod:
            prod_nombre = prod.nombre
            subtotal = cantidad * prod.precio_venta

    if fecha_recibida:
        fecha_obj = datetime.strptime(fecha_recibida, '%Y-%m-%d')
    else:
        fecha_obj = datetime.now()

    nueva_deuda = DeudaCierre(
        concepto=concepto,
        producto_id=producto_id if producto_id else 0,
        producto_nombre=prod_nombre,
        cantidad=cantidad,
        subtotal=subtotal,
        estado='pendiente',
        fecha=fecha_obj
    )

    db.session.add(nueva_deuda)
    db.session.commit()
    flash("Deuda / Fiado registrado correctamente.", "success")
    return redirect(url_for('vista_deudas'))


@app.route('/deudas/cobrar/<int:id>', methods=['POST'])
def cobrar_deuda(id):
    if 'user' not in session:
        return redirect(url_for('login'))

    deuda = DeudaCierre.query.get_or_404(id)
    if deuda.estado == 'pagado':
        flash(f"La deuda de '{deuda.concepto}' ya estaba cobrada.", "info")
        return redirect(url_for('vista_deudas'))

    try:
        deuda.estado = 'pagado'
        db.session.commit()
        flash(f"Deuda de '{deuda.concepto}' marcada como cobrada.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Error al cobrar la deuda: {str(e)}", "danger")

    return redirect(url_for('vista_deudas'))


@app.route('/propietarios', methods=['GET', 'POST'])
def gestionar_propietarios():
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    if request.method == 'POST':
        nombre = request.form.get('nombre')
        descripcion = request.form.get('descripcion')

        if nombre:
            nuevo = Propietario(nombre=nombre, descripcion=descripcion)
            db.session.add(nuevo)
            db.session.commit()
            return redirect(url_for('gestionar_propietarios'))

    lista_propietarios = Propietario.query.all()
    return render_template('admin_gestion.html', propietarios=lista_propietarios)


@app.route('/eliminar_propietario/<int:id>', methods=['POST'])
def eliminar_propietario(id):
    if 'user' in session and session.get('rol') == 'admin':
        p = Propietario.query.get_or_404(id)
        db.session.delete(p)
        db.session.commit()
    return redirect(url_for('gestionar_propietarios'))


@app.route('/')
def inicio():
    """Redirige automáticamente según el rol del usuario conectado."""
    if 'user' not in session:
        return redirect(url_for('login'))

    if session.get('rol') == 'admin':
        return redirect(url_for('vista_admin'))
    else:
        return redirect(url_for('vista_cierre'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        user = Usuario.query.filter_by(username=username, password=password).first()

        if user:
            session['user'] = user.username
            session['rol'] = user.rol
            session['nombre'] = user.nombre
            return redirect(url_for('inicio'))
        else:
            flash("Usuario o contraseña incorrectos", "error")

    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


# -----------------------------------------------------------------#
# GESTIÓN DE ALMACENES Y PROVEEDORES
# -----------------------------------------------------------------#
@app.route('/admin/tipo-operacion/nuevo', methods=['POST'])
def guardar_tipo_operacion():
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    nombre = request.form.get('nombre')
    comportamiento = request.form.get('comportamiento')

    if nombre and comportamiento:
        codigo = comportamiento.lower() + "_" + str(int(time.time()))

        req_origen = comportamiento in ['traslado', 'salida']
        req_destino = comportamiento in ['traslado', 'entrada']

        nuevo_tipo = TipoOperacion(
            nombre=nombre.strip(),
            codigo=codigo,
            requiere_origen=req_origen,
            requiere_destino=req_destino
        )
        db.session.add(nuevo_tipo)
        db.session.commit()
        flash("Tipo de operación creado exitosamente", "info")

    return redirect(url_for('vista_gestion_entidades'))


@app.route('/admin/tipo-operacion/eliminar/<int:id>', methods=['POST'])
def eliminar_tipo_operacion(id):
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    tipo = TipoOperacion.query.get_or_404(id)
    db.session.delete(tipo)
    db.session.commit()
    flash("Tipo de operación eliminado", "info")
    return redirect(url_for('vista_gestion_entidades'))


@app.route('/admin/concepto/nuevo', methods=['POST'])
def guardar_concepto():
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    nombre = request.form.get('nombre')
    tipo_id = request.form.get('tipo_id')

    if nombre and tipo_id:
        nuevo_concepto = ConceptoMovimiento(
            nombre=nombre.strip(),
            tipo_id=int(tipo_id)
        )
        db.session.add(nuevo_concepto)
        db.session.commit()

    return redirect(url_for('vista_gestion_entidades'))


@app.route('/admin/concepto/eliminar/<int:id>', methods=['POST'])
def eliminar_concepto(id):
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    concepto = ConceptoMovimiento.query.get_or_404(id)
    db.session.delete(concepto)
    db.session.commit()
    flash("Concepto eliminado", "info")
    return redirect(url_for('vista_gestion_entidades'))


@app.route('/api/tipos-operacion')
@app.route('/api/tipos_operacion')
def api_obtener_tipos_operacion():
    tipos = TipoOperacion.query.all()
    res = []
    for t in tipos:
        res.append({
            'id': t.id,
            'nombre': t.nombre,
            'requiere_origen': t.requiere_origen,
            'requiere_destino': t.requiere_destino,
            'conceptos': [{'id': c.id, 'nombre': c.nombre} for c in t.conceptos]
        })
    return jsonify(res)


@app.route('/admin/gestion-entidades', methods=['GET'])
def vista_gestion_entidades():
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    almacenes = Almacen.query.all()
    proveedores = Proveedor.query.all()
    tipos_operacion = TipoOperacion.query.all()
    conceptos = ConceptoMovimiento.query.all()
    propietarios = Propietario.query.all()

    return render_template(
        'admin_gestion.html',
        almacenes=almacenes,
        proveedores=proveedores,
        tipos_operacion=tipos_operacion,
        conceptos=conceptos,
        propietarios=propietarios
    )


@app.route('/admin/almacen/nuevo', methods=['POST'])
def guardar_almacen():
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    nombre = request.form.get('nombre')
    ubicacion = request.form.get('ubicacion')
    es_area_venta = 'es_area_venta' in request.form

    if Almacen.query.filter_by(nombre=nombre).first():
        flash("Ya existe un almacén con ese nombre.", "error")
        return redirect(url_for('vista_gestion_entidades'))

    nuevo_almacen = Almacen(nombre=nombre, ubicacion=ubicacion, es_area_venta=es_area_venta)
    db.session.add(nuevo_almacen)
    db.session.commit()
    flash("Almacén registrado con éxito", "info")
    return redirect(url_for('vista_gestion_entidades'))


@app.route('/admin/almacen/eliminar/<int:id>', methods=['POST'])
def eliminar_almacen(id):
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    almacen = Almacen.query.get_or_404(id)
    db.session.delete(almacen)
    db.session.commit()
    return redirect(url_for('vista_gestion_entidades'))


@app.route('/admin/proveedor/nuevo', methods=['POST'])
def guardar_proveedor():
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    nombre = request.form.get('nombre')
    telefono = request.form.get('telefono')
    contacto = request.form.get('contacto')

    if Proveedor.query.filter_by(nombre=nombre).first():
        flash("Ya existe un proveedor con ese nombre.", "error")
        return redirect(url_for('vista_gestion_entidades'))

    nuevo_proveedor = Proveedor(nombre=nombre, telefono=telefono, contacto=contacto)
    db.session.add(nuevo_proveedor)
    db.session.commit()
    flash("Proveedor registrado con éxito", "info")
    return redirect(url_for('vista_gestion_entidades'))


@app.route('/admin/proveedor/eliminar/<int:id>', methods=['POST'])
def eliminar_proveedor(id):
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    proveedor = Proveedor.query.get_or_404(id)
    db.session.delete(proveedor)
    db.session.commit()
    return redirect(url_for('vista_gestion_entidades'))


@app.route('/cierre')
def vista_cierre():
    username = session.get('user')
    usuario_actual = Usuario.query.filter_by(username=username).first()

    if not usuario_actual:
        return redirect(url_for('login'))

    almacen_id = usuario_actual.almacen_id

    productos = Producto.query.filter(or_(Producto.activo == True, Producto.activo.is_(None))).all()

    for prod in productos:
        stock_alm = StockAlmacen.query.filter_by(
            producto_id=prod.id,
            almacen_id=almacen_id
        ).first()

        cantidad_actual = stock_alm.cantidad if stock_alm else 0.0

        prod.stock_en_almacen = cantidad_actual
        prod.stock_final_inicial = cantidad_actual

    productos.sort(key=lambda p: (p.stock_en_almacen <= 0, p.nombre.lower()))

    hoy = date.today()
    deudas_pendientes = DeudaCierre.query.filter(
        DeudaCierre.estado == 'pendiente',
        func.date(DeudaCierre.fecha) == hoy
    ).all()

    total_deudas_dia = sum(d.subtotal for d in deudas_pendientes if d.subtotal)

    return render_template('cierre.html', productos=productos, total_deudas_dia=total_deudas_dia)


@app.route("/admin")
def vista_admin():
    if "user" not in session or session.get("rol") != "admin":
        return redirect(url_for("login"))

    almacenes = Almacen.query.all()
    proveedores = Proveedor.query.all()
    propietarios = Propietario.query.all()
    tipos_operacion = TipoOperacion.query.all()
    conceptos = ConceptoMovimiento.query.all()

    conceptos_json = [
        {"id": c.id, "tipo_id": c.tipo_id, "nombre": c.nombre}
        for c in conceptos
    ]

    propietario_filtro_id = request.args.get("propietario_id", "todos")

    query_activos = Producto.query.filter(or_(Producto.activo == True, Producto.activo.is_(None)))

    if propietario_filtro_id != "todos" and propietario_filtro_id.isdigit():
        productos = query_activos.filter_by(
            propietario_id=int(propietario_filtro_id)
        ).all()
    else:
        productos = query_activos.all()

    productos.sort(key=lambda p: (p.cantidad_total <= 0, p.nombre.lower()))

    inversion_stock = 0.0
    valor_venta = 0.0

    for p in productos:
        stock_total = p.cantidad_total
        costo = p.precio_costo or 0.0
        precio = p.precio_venta or 0.0

        inversion_stock += costo * stock_total
        valor_venta += precio * stock_total

    ganancia_proyectada = valor_venta - inversion_stock
    efectivo_caja = session.get("efectivo_caja", 0.0)

    return render_template(
        "admin_almacenes.html",
        almacenes=almacenes,
        proveedores=proveedores,
        propietarios=propietarios,
        tipos_operacion=tipos_operacion,
        conceptos=conceptos,
        conceptos_json=conceptos_json,
        productos=productos,
        propietario_filtro_id=str(propietario_filtro_id),
        total_invertido=inversion_stock,
        total_venta_estimada=valor_venta,
        ganancia_potencial=ganancia_proyectada,
        efectivo_caja=efectivo_caja,
        hoy=date.today(),
    )


@app.route('/trasladar_stock', methods=['POST'])
def trasladar_stock():
    if 'user' not in session:
        return redirect(url_for('login'))

    producto_id = request.form.get('producto_id', type=int)
    tipo_op_id = request.form.get('tipo_operacion_id', type=int)
    concepto_id = request.form.get('concepto_id', type=int)
    origen_id = request.form.get('almacen_origen_id', type=int)
    destino_id = request.form.get('almacen_destino_id', type=int)
    cantidad = round(float(request.form.get('cantidad', 0.0) or 0.0), 2)

    if not producto_id or not tipo_op_id or cantidad <= 0:
        flash("Datos de movimiento inválidos o cantidad menor/igual a cero.", "error")
        return redirect(request.referrer or url_for('vista_admin'))

    producto = Producto.query.get_or_404(producto_id)
    tipo_op = TipoOperacion.query.get_or_404(tipo_op_id)

    requiere_origen = bool(tipo_op.requiere_origen)
    requiere_destino = bool(tipo_op.requiere_destino)

    if requiere_origen and not origen_id:
        flash("Debes seleccionar un almacén de origen para esta operación.", "error")
        return redirect(request.referrer or url_for('vista_admin'))

    if requiere_destino and not destino_id:
        flash("Debes seleccionar un almacén de destino para esta operación.", "error")
        return redirect(request.referrer or url_for('vista_admin'))

    if requiere_origen and requiere_destino and origen_id == destino_id:
        flash("El almacén de origen y destino no pueden ser el mismo.", "error")
        return redirect(request.referrer or url_for('vista_admin'))

    try:
        if requiere_origen:
            stock_origen = StockAlmacen.query.filter_by(
                producto_id=producto_id,
                almacen_id=origen_id
            ).first()
            disponible_origen = round(float(stock_origen.cantidad or 0.0), 2) if stock_origen else 0.0
            if not stock_origen or disponible_origen < cantidad:
                flash(
                    f"Stock insuficiente en el almacén de origen (Disponible: {disponible_origen}).",
                    "error"
                )
                return redirect(request.referrer or url_for('vista_admin'))
            stock_origen.cantidad = round(disponible_origen - cantidad, 2)

        if requiere_destino:
            stock_destino = StockAlmacen.query.filter_by(
                producto_id=producto_id,
                almacen_id=destino_id
            ).first()
            if stock_destino:
                actual_destino = round(float(stock_destino.cantidad or 0.0), 2)
                stock_destino.cantidad = round(actual_destino + cantidad, 2)
            else:
                stock_destino = StockAlmacen(
                    producto_id=producto_id,
                    almacen_id=destino_id,
                    cantidad=cantidad
                )
                db.session.add(stock_destino)

        usuario_actual = Usuario.query.filter_by(username=session.get('user')).first()
        movimiento = MovimientoStock(
            producto_id=producto_id,
            tipo_operacion_id=tipo_op_id,
            concepto_id=concepto_id if concepto_id else None,
            almacen_origen_id=origen_id if requiere_origen else None,
            almacen_destino_id=destino_id if requiere_destino else None,
            cantidad=cantidad,
            usuario_id=usuario_actual.id if usuario_actual else None
        )
        db.session.add(movimiento)
        db.session.commit()

        flash("Movimiento de stock registrado correctamente.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Error al registrar el movimiento: {str(e)}", "error")

    return redirect(request.referrer or url_for('vista_admin'))


@app.route('/guardar_producto', methods=['POST'])
def guardar_producto():
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    try:
        nombre = request.form.get('nombre')
        almacen_id = request.form.get('almacen_id', type=int)
        cantidad = float(request.form.get('cantidad', 0))
        unidad_medida = request.form.get('unidad_medida', 'u')
        precio_costo = float(request.form.get('precio_costo', 0))
        precio_venta = float(request.form.get('precio_venta', 0))
        estado_pago = request.form.get('estado_pago')

        proveedor_id = int(request.form.get('proveedor_id')) if request.form.get('proveedor_id') else None
        propietario_id = int(request.form.get('propietario_id')) if request.form.get('propietario_id') else None

        fecha_venc_raw = request.form.get('fecha_vencimiento')
        fecha_vencimiento = datetime.strptime(fecha_venc_raw, '%Y-%m-%d').date() if fecha_venc_raw else None

        nuevo_producto = Producto(
            nombre=nombre,
            unidad_medida=unidad_medida,
            precio_costo=precio_costo,
            precio_venta=precio_venta,
            proveedor_id=proveedor_id,
            propietario_id=propietario_id,
            fecha_vencimiento=fecha_vencimiento
        )
        db.session.add(nuevo_producto)
        db.session.flush()

        if almacen_id and cantidad > 0:
            nuevo_stock = StockAlmacen(
                almacen_id=almacen_id,
                producto_id=nuevo_producto.id,
                cantidad=cantidad
            )
            db.session.add(nuevo_stock)

        if estado_pago == 'Pendiente' and proveedor_id:
            monto_deuda = precio_costo * cantidad

            nueva_cuenta = CuentaPorPagar(
                proveedor_id=proveedor_id,
                producto_id=nuevo_producto.id,
                cantidad=cantidad,
                monto_total=monto_deuda,
                monto_pendiente=monto_deuda,
                fecha=datetime.now(),
                estado='pendiente'
            )
            db.session.add(nueva_cuenta)

        db.session.commit()
        flash("Producto registrado con éxito y cuenta por pagar asociada.", "success")

    except Exception as e:
        db.session.rollback()
        flash(f"Error al registrar el producto: {str(e)}", "danger")

    return redirect(request.referrer or url_for('vista_admin'))


@app.route('/eliminar_producto/<int:id>', methods=['POST'])
def eliminar_producto(id):
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    producto = Producto.query.get_or_404(id)
    producto.activo = False
    db.session.commit()

    flash(f"El producto '{producto.nombre}' ha sido retirado del inventario activo.", "info")
    return redirect(url_for('vista_admin'))


@app.route('/procesar_cierre', methods=['POST'])
def procesar_cierre():
    if 'user' not in session:
        return jsonify({'success': False, 'message': 'Sesión no iniciada'}), 401

    username = session.get('user')
    usuario_actual = Usuario.query.filter_by(username=username).first()

    if not usuario_actual or not usuario_actual.almacen_id:
        return jsonify({'success': False, 'message': 'Error: Tu usuario no tiene un almacén asignado.'}), 400

    almacen_usuario_id = usuario_actual.almacen_id

    data = request.get_json()
    if not data:
        return jsonify({'success': False, 'message': 'Datos inválidos'}), 400

    efectivo_caja = float(data.get('efectivo_caja', 0.0))
    total_transferencias = float(data.get('total_transferencias', 0.0))
    observaciones = data.get('observaciones', '').strip()
    productos_cierre = data.get('productos', [])
    deudas_cierre = data.get('deudas', [])

    total_bruto_general = 0.0
    ventas_dayana = 0.0
    tiene_cristian = False

    for p_data in productos_cierre:
        subtotal_prod = float(p_data.get('subtotal', 0.0))
        total_bruto_general += subtotal_prod

        p_id = int(p_data['id'])
        producto_check = Producto.query.get(p_id)
        if producto_check and producto_check.propietario:
            prop_nombre = producto_check.propietario.nombre.lower()
            prop_id = producto_check.propietario.id

            if prop_id == 1 or 'dayana' in prop_nombre:
                ventas_dayana += subtotal_prod
            if prop_id == 2 or 'cristian' in prop_nombre:
                tiene_cristian = True

    deudas_directas = float(data.get('total_deudas', 0.0) or 0.0)
    total_deudas = (
        sum(float(d.get('subtotal', 0.0)) for d in deudas_cierre)
        if deudas_cierre
        else deudas_directas
    )

    descuento_cristian = 1000.0 if tiene_cristian else 0.0
    comision_dayana = ventas_dayana * 0.03
    descuento_total = descuento_cristian + comision_dayana

    total_esperado = total_bruto_general - descuento_total - total_transferencias - total_deudas
    diferencia = efectivo_caja - total_esperado

    try:
        nuevo_cierre = CierreDia(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            efectivo_caja=efectivo_caja,
            total_transferencias=total_transferencias,
            total_deudas=total_deudas,
            total_esperado=total_esperado,
            diferencia=diferencia,
            observaciones=observaciones
        )
        db.session.add(nuevo_cierre)
        db.session.flush()

        for p_data in productos_cierre:
            p_id = int(p_data['id'])
            entradas = round(float(p_data.get('entradas', 0.0)), 2)
            stock_final = round(float(p_data.get('stock_final', 0.0)), 2)
            vendidos = round(float(p_data.get('vendidos', 0.0)), 2)
            subtotal = round(float(p_data.get('subtotal', 0.0)), 2)

            producto = Producto.query.get(p_id)
            if producto:
                stock_inicial_calculado = round(stock_final + vendidos - entradas, 2)
                prop_nombre = producto.propietario.nombre if producto.propietario else "Sin Propietario"

                detalle = DetalleCierre(
                    cierre_id=nuevo_cierre.id,
                    producto_id=producto.id,
                    nombre_producto=producto.nombre,
                    propietario_nombre=prop_nombre,
                    precio_costo=producto.precio_costo or 0.0,
                    propietario_id=producto.propietario_id,
                    proveedor_id=producto.proveedor_id,
                    precio_venta=producto.precio_venta,
                    stock_inicial=stock_inicial_calculado,
                    entradas=entradas,
                    stock_final=stock_final,
                    vendidos=vendidos,
                    subtotal=subtotal
                )
                db.session.add(detalle)

                stock_almacen = StockAlmacen.query.filter_by(
                    producto_id=producto.id,
                    almacen_id=almacen_usuario_id
                ).first()

                if stock_almacen:
                    stock_almacen.cantidad = stock_final
                else:
                    nuevo_stock = StockAlmacen(
                        producto_id=producto.id,
                        almacen_id=almacen_usuario_id,
                        cantidad=stock_final
                    )
                    db.session.add(nuevo_stock)

        for d_data in deudas_cierre:
            deuda = DeudaCierre(
                cierre_id=nuevo_cierre.id,
                producto_id=int(d_data.get('producto_id', 0)),
                producto_nombre=d_data.get('producto_nombre', ''),
                concepto=d_data.get('concepto', ''),
                cantidad=float(d_data.get('cantidad', 0.0)),
                subtotal=float(d_data.get('subtotal', 0.0))
            )
            db.session.add(deuda)

        db.session.commit()
        return jsonify({'success': True, 'message': 'Cierre procesado correctamente'})

    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500


@app.route('/editar_producto/<int:id>', methods=['POST'])
def editar_producto(id):
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    producto = Producto.query.get_or_404(id)

    producto.nombre = request.form.get('nombre')
    producto.categoria = (request.form.get('categoria') or 'General').strip()
    producto.descripcion = (request.form.get('descripcion') or '').strip()

    # Si viene un archivo subido en request.files['imagen'], guárdalo;
    # si no, respeta lo que ya tenía producto.imagen (o texto si lo envían como form)
    archivo_imagen = request.files.get('imagen') if hasattr(request, 'files') else None
    if archivo_imagen and archivo_imagen.filename:
        ruta_guardada = guardar_imagen_producto(archivo_imagen)
        if ruta_guardada:
            producto.imagen = ruta_guardada
    elif 'imagen' in request.form:
        producto.imagen = (request.form.get('imagen') or '').strip()

    producto.unidad_medida = request.form.get('unidad_medida', 'u')
    producto.precio_costo = float(request.form.get('precio_costo', 0.0))
    producto.precio_venta = float(request.form.get('precio_venta', 0.0))

    proveedor_id = request.form.get('proveedor_id')
    producto.proveedor_id = int(proveedor_id) if proveedor_id else None

    propietario_id = request.form.get('propietario_id')
    producto.propietario_id = int(propietario_id) if propietario_id else None

    fecha_venc_str = request.form.get('fecha_vencimiento')
    if fecha_venc_str:
        try:
            producto.fecha_vencimiento = datetime.strptime(fecha_venc_str, '%Y-%m-%d').date()
        except ValueError:
            producto.fecha_vencimiento = None
    else:
        producto.fecha_vencimiento = None

    db.session.commit()
    flash("Producto actualizado exitosamente", "info")
    return redirect(url_for('vista_admin'))


# -----------------------------------------------------------------#
# CONSULTA DE CIERRES Y REPORTES (ADMIN)
# -----------------------------------------------------------------#
@app.route('/admin/cierres')
def vista_reporte_cierres():
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    fecha_inicio_str = request.args.get('fecha_inicio')
    fecha_fin_str = request.args.get('fecha_fin')
    propietario_id = request.args.get('propietario_id')
    proveedor_id = request.args.get('proveedor_id')

    query = CierreDia.query

    if propietario_id or proveedor_id:
        query = query.join(DetalleCierre)
        if propietario_id:
            query = query.filter(
                or_(
                    DetalleCierre.propietario_id == int(propietario_id),
                    DetalleCierre.producto.has(
                        Producto.propietario_id == int(propietario_id)
                    ),
                )
            )
        if proveedor_id:
            query = query.filter(
                or_(
                    DetalleCierre.proveedor_id == int(proveedor_id),
                    DetalleCierre.producto.has(
                        Producto.proveedor_id == int(proveedor_id)
                    ),
                )
            )

    if fecha_inicio_str and fecha_fin_str:
        fecha_inicio = datetime.strptime(fecha_inicio_str, '%Y-%m-%d')
        fecha_fin = datetime.strptime(
            fecha_fin_str + ' 23:59:59', '%Y-%m-%d %H:%M:%S'
        )
        query = query.filter(
            CierreDia.fecha >= fecha_inicio, CierreDia.fecha <= fecha_fin
        )

    cierres = query.distinct().order_by(CierreDia.fecha.desc()).all()

    for c in cierres:
        deudas_guardadas = float(c.total_deudas or 0.0)
        if deudas_guardadas > 0:
            deudas_dia_cierre = deudas_guardadas
            esperado_efectivo = float(c.total_esperado or 0.0)
            diferencia_real = float(c.efectivo_caja or 0.0) - esperado_efectivo
        else:
            fecha_cierre = c.fecha.date() if c.fecha else None
            deudas_fecha = (
                DeudaCierre.query.filter(
                    func.date(DeudaCierre.fecha) == fecha_cierre
                ).all()
                if fecha_cierre
                else []
            )
            deudas_dia_cierre = sum(float(d.subtotal or 0.0) for d in deudas_fecha)
            esperado_efectivo = float(c.total_esperado or 0.0) - deudas_dia_cierre
            diferencia_real = float(c.efectivo_caja or 0.0) - esperado_efectivo

        c.deudas_dia_vista = deudas_dia_cierre
        c.esperado_efectivo_vista = esperado_efectivo
        c.diferencia_real_vista = diferencia_real

    resumen = {
        'total_esperado': 0.0,
        'total_transferencias': 0.0,
        'efectivo_caja': 0.0,
        'total_deudas': 0.0,
        'diferencia': 0.0,
        'subtotal_filtrado': 0.0,
        'costo_filtrado': 0.0,
        'ganancia_filtrada': 0.0,
        'productos': {},
    }

    for c in cierres:
        resumen['total_esperado'] += c.esperado_efectivo_vista
        resumen['total_transferencias'] += float(c.total_transferencias or 0.0)
        resumen['efectivo_caja'] += float(c.efectivo_caja or 0.0)
        resumen['total_deudas'] += c.deudas_dia_vista
        resumen['diferencia'] += c.diferencia_real_vista

        for d in c.detalles:
            d_prop_id = getattr(d, 'propietario_id', None) or (
                d.producto.propietario_id if d.producto else None
            )
            d_prov_id = getattr(d, 'proveedor_id', None) or (
                d.producto.proveedor_id if d.producto else None
            )

            if propietario_id and str(d_prop_id) != str(propietario_id):
                continue
            if proveedor_id and str(d_prov_id) != str(proveedor_id):
                continue

            precio_costo_unitario = (
                d.precio_costo
                if (hasattr(d, 'precio_costo') and d.precio_costo and d.precio_costo > 0)
                else (d.producto.precio_costo if d.producto else 0.0)
            )
            precio_venta_unitario = (
                d.precio_venta
                if (hasattr(d, 'precio_venta') and d.precio_venta is not None)
                else (d.producto.precio_venta if d.producto else 0.0)
            )

            costo_total_item = d.vendidos * precio_costo_unitario
            ganancia_item = d.subtotal - costo_total_item

            nombre = d.nombre_producto
            if nombre not in resumen['productos']:
                resumen['productos'][nombre] = {
                    'vendidos': 0,
                    'subtotal': 0.0,
                    'costo': 0.0,
                    'ganancia': 0.0,
                    'precio_costo': precio_costo_unitario,
                    'precio_venta': precio_venta_unitario,
                }

            resumen['productos'][nombre]['vendidos'] += d.vendidos
            resumen['productos'][nombre]['subtotal'] += d.subtotal
            resumen['productos'][nombre]['costo'] += costo_total_item
            resumen['productos'][nombre]['ganancia'] += ganancia_item

            if resumen['productos'][nombre]['vendidos'] > 0:
                resumen['productos'][nombre]['precio_venta'] = (
                    resumen['productos'][nombre]['subtotal']
                    / resumen['productos'][nombre]['vendidos']
                )

            resumen['subtotal_filtrado'] += d.subtotal
            resumen['costo_filtrado'] += costo_total_item
            resumen['ganancia_filtrada'] += ganancia_item

    propietarios_list = Propietario.query.all()
    proveedores_list = Proveedor.query.all()

    proveedor_seleccionado = None
    whatsapp_url = ''

    if proveedor_id:
        proveedor_seleccionado = Proveedor.query.get(proveedor_id)

        if proveedor_seleccionado:
            lineas_msg = [
                f'Hola *{proveedor_seleccionado.nombre}*, este es el reporte de los'
                ' productos vendidos:'
            ]
            lineas_msg.append('-----------------------------')

            for nombre, datos in resumen['productos'].items():
                if datos['vendidos'] > 0:
                    lineas_msg.append(
                        f"▪ {nombre}: {datos['vendidos']} uds x"
                        f" ${datos['precio_costo']:,.2f} = ${datos['costo']:,.2f}"
                    )

            lineas_msg.append('-----------------------------')
            lineas_msg.append(f"*TOTAL A PAGAR:* ${resumen['costo_filtrado']:,.2f}")

            texto_codificado = urllib.parse.quote('\n'.join(lineas_msg))
            telefono = (
                (proveedor_seleccionado.telefono or '')
                .replace(' ', '')
                .replace('+', '')
            )

            if telefono:
                whatsapp_url = f'https://wa.me/{telefono}?text={texto_codificado}'
            else:
                whatsapp_url = f'https://api.whatsapp.com/send?text={texto_codificado}'

    return render_template(
        'admin_cierres.html',
        cierres=cierres,
        resumen=resumen,
        fecha_inicio=fecha_inicio_str,
        fecha_fin=fecha_fin_str,
        propietario_id=propietario_id,
        proveedor_id=proveedor_id,
        propietarios=propietarios_list,
        proveedores=proveedores_list,
        whatsapp_url=whatsapp_url,
    )


@app.route('/admin/cierres/<int:id_cierre>/detalle')
def obtener_detalle_cierre(id_cierre):
    """Devuelve los detalles de un cierre específico en formato JSON para el modal."""
    if 'user' not in session or session.get('rol') != 'admin':
        return jsonify({'success': False, 'message': 'No autorizado'}), 403

    cierre = CierreDia.query.get_or_404(id_cierre)
    detalles = []

    ganancias_por_propietario = {}
    ventas_brutas_por_propietario = {}
    descuentos_por_propietario = {}

    for d in cierre.detalles:
        producto = db.session.get(Producto, d.producto_id) if d.producto_id else None

        precio_costo = float(
            d.precio_costo
            if (hasattr(d, 'precio_costo') and d.precio_costo and d.precio_costo > 0)
            else ((producto.precio_costo if producto else 0.0) or 0.0)
        )
        precio_venta = float(
            d.precio_venta
            if (hasattr(d, 'precio_venta') and d.precio_venta is not None)
            else ((producto.precio_venta if producto else 0.0) or 0.0)
        )
        vendidos = float(d.vendidos or 0.0)
        subtotal = float(d.subtotal or 0.0)

        if hasattr(d, 'propietario_nombre') and d.propietario_nombre:
            propietario_nombre = d.propietario_nombre
        elif producto and producto.propietario:
            propietario_nombre = producto.propietario.nombre
        else:
            propietario_nombre = 'Sin Propietario'

        ganancia_item = vendidos * (precio_venta - precio_costo)

        if propietario_nombre not in ganancias_por_propietario:
            ganancias_por_propietario[propietario_nombre] = 0.0
            descuentos_por_propietario[propietario_nombre] = {
                'tipo': None,
                'monto': 0.0,
            }

        ganancias_por_propietario[propietario_nombre] += ganancia_item

        if propietario_nombre not in ventas_brutas_por_propietario:
            ventas_brutas_por_propietario[propietario_nombre] = 0.0
        ventas_brutas_por_propietario[propietario_nombre] += subtotal

        detalles.append({
            'nombre_producto': d.nombre_producto,
            'precio_venta': precio_venta,
            'stock_inicial': float(d.stock_inicial or 0.0),
            'entradas': float(d.entradas or 0.0),
            'stock_final': float(d.stock_final or 0.0),
            'vendidos': vendidos,
            'subtotal': subtotal,
        })

    for propietario_nombre in ganancias_por_propietario:
        nombre_lower = propietario_nombre.strip().lower()

        if 'cristian' in nombre_lower:
            descuento = 1000.0
            ganancias_por_propietario[propietario_nombre] -= descuento
            descuentos_por_propietario[propietario_nombre] = {
                'label': 'Salario',
                'monto': descuento,
            }

        elif 'dayana' in nombre_lower:
            venta_dayana = ventas_brutas_por_propietario.get(propietario_nombre, 0.0)
            descuento = venta_dayana * 0.03
            ganancias_por_propietario[propietario_nombre] -= descuento
            descuentos_por_propietario[propietario_nombre] = {
                'label': 'Comisión 3%',
                'monto': descuento,
            }

    deudas_guardadas = float(cierre.total_deudas or 0.0)
    if deudas_guardadas > 0:
        deudas_dia = deudas_guardadas
        esperado_efectivo = float(cierre.total_esperado or 0.0)
        diferencia_real = float(cierre.efectivo_caja or 0.0) - esperado_efectivo
    else:
        fecha_cierre = cierre.fecha.date() if cierre.fecha else None
        deudas_fecha = (
            DeudaCierre.query.filter(
                func.date(DeudaCierre.fecha) == fecha_cierre
            ).all()
            if fecha_cierre
            else []
        )
        deudas_dia = sum(float(d.subtotal or 0.0) for d in deudas_fecha)
        esperado_efectivo = float(cierre.total_esperado or 0.0) - deudas_dia
        diferencia_real = float(cierre.efectivo_caja or 0.0) - esperado_efectivo

    return jsonify({
        'success': True,
        'cierre': {
            'id': cierre.id,
            'fecha': cierre.fecha.strftime('%d/%m/%Y %I:%M %p') if cierre.fecha else '',
            'usuario_nombre': cierre.usuario_nombre,
            'total_esperado': esperado_efectivo,
            'total_transferencias': float(cierre.total_transferencias or 0.0),
            'total_deudas': deudas_dia,
            'efectivo_caja': float(cierre.efectivo_caja or 0.0),
            'diferencia': diferencia_real,
            'observaciones': cierre.observaciones or '',
        },
        'detalles': detalles,
        'ganancias_propietarios': ganancias_por_propietario,
        'ventas_brutas_propietarios': ventas_brutas_por_propietario,
        'descuentos_propietarios': descuentos_por_propietario,
    })

# -----------------------------------------------------------------#
# CUENTAS POR PAGAR
# -----------------------------------------------------------------#
@app.route('/admin/cuentas-por-pagar')
def cuentas_por_pagar():
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    proveedor_id = request.args.get('proveedor')

    query = CuentaPorPagar.query.filter(
        CuentaPorPagar.monto_pendiente > 0,
        CuentaPorPagar.estado != 'pagado'
    )

    if proveedor_id:
        query = query.filter(CuentaPorPagar.proveedor_id == proveedor_id)

    cuentas = query.all()
    total_adeudado = sum(c.monto_pendiente for c in cuentas)
    proveedores = Proveedor.query.all()
    historial = HistorialPago.query.order_by(HistorialPago.fecha_pago.desc()).all()

    proveedor_obj = Proveedor.query.get(proveedor_id) if proveedor_id else None
    mensaje_wa = ""
    if proveedor_obj:
        detalles = []
        for c in cuentas:
            prod = Producto.query.get(c.producto_id) if c.producto_id else None
            nombre_prod = prod.nombre if prod else "Producto/Servicio"
            detalles.append(f"- {nombre_prod} (Cant: {c.cantidad}): ${c.monto_pendiente:.2f}")

        texto_detalles = "%0A".join(detalles)
        mensaje_wa = f"Hola {proveedor_obj.nombre}, te adjunto el resumen de cuentas pendientes:%0A%0A{texto_detalles}%0A%0ATotal pendiente: ${total_adeudado:.2f}"

    return render_template(
        'cuentas_por_pagar.html',
        cuentas=cuentas,
        total_adeudado=total_adeudado,
        proveedores=proveedores,
        proveedor_seleccionado=proveedor_id,
        proveedor_obj=proveedor_obj,
        mensaje_wa=mensaje_wa,
        historial=historial
    )


@app.route('/admin/pagar-cuenta/<int:id>', methods=['POST'])
def pagar_cuenta_proveedor(id):
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    cuenta = CuentaPorPagar.query.get_or_404(id)

    try:
        cantidad_a_pagar = int(request.form.get('cantidad_a_pagar', 1))
    except (TypeError, ValueError):
        cantidad_a_pagar = 1

    if cantidad_a_pagar <= 0:
        return redirect(url_for('cuentas_por_pagar'))

    cantidad_a_pagar = min(cantidad_a_pagar, cuenta.cantidad)

    precio_unitario = cuenta.monto_pendiente / cuenta.cantidad if cuenta.cantidad > 0 else 0
    monto_a_pagar = precio_unitario * cantidad_a_pagar

    nombre_prod = cuenta.producto.nombre if cuenta.producto else "Producto General"
    pago = HistorialPago(
        proveedor_nombre=cuenta.proveedor.nombre if cuenta.proveedor else "Sin Proveedor",
        producto_nombre=f"{nombre_prod} (x{cantidad_a_pagar})",
        monto_pagado=monto_a_pagar
    )
    db.session.add(pago)

    cuenta.cantidad -= cantidad_a_pagar
    cuenta.monto_pendiente -= monto_a_pagar

    if cuenta.cantidad <= 0 or cuenta.monto_pendiente <= 0:
        cuenta.cantidad = 0
        cuenta.monto_pendiente = 0
        cuenta.estado = 'pagado'

    db.session.commit()
    return redirect(url_for('cuentas_por_pagar'))


# -----------------------------------------------------------------#
# GESTIÓN DE USUARIOS
# -----------------------------------------------------------------#
@app.route('/admin/usuarios')
def vista_usuarios():
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    usuarios = Usuario.query.all()
    almacenes = Almacen.query.all()
    return render_template('admin_usuarios.html', usuarios=usuarios, almacenes=almacenes)


@app.route('/admin/usuarios/nuevo', methods=['POST'])
def guardar_usuario():
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    username = request.form.get('username')
    nombre = request.form.get('nombre')
    password = request.form.get('password')
    rol = request.form.get('rol')
    almacen_id = request.form.get('almacen_id')

    if Usuario.query.filter_by(username=username).first():
        flash("El nombre de usuario ya existe.", "error")
        return redirect(url_for('vista_usuarios'))

    nuevo_user = Usuario(
        username=username,
        nombre=nombre,
        password=password,
        rol=rol,
        almacen_id=almacen_id if almacen_id else None
    )

    db.session.add(nuevo_user)
    db.session.commit()

    flash("Usuario creado y vinculado al almacén exitosamente.", "success")
    return redirect(url_for('vista_usuarios'))


@app.route('/admin/usuarios/cambiar-password/<int:id>', methods=['POST'])
def admin_cambiar_password(id):
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    usuario = Usuario.query.get_or_404(id)
    nuevo_password = request.form.get('nuevo_password')

    if nuevo_password:
        usuario.password = nuevo_password
        db.session.commit()
        flash(f"Contraseña de '{usuario.username}' actualizada exitosamente.", "success")
    else:
        flash("La contraseña no puede estar vacía.", "danger")

    return redirect(url_for('vista_usuarios'))


@app.route('/perfil/cambiar-password', methods=['POST'])
def cambiar_mi_password():
    if 'user' not in session:
        return redirect(url_for('login'))

    username_actual = session.get('user')
    usuario = Usuario.query.filter_by(username=username_actual).first()

    if not usuario:
        return redirect(url_for('login'))

    password_actual = request.form.get('password_actual')
    nuevo_password = request.form.get('nuevo_password')
    confirmar_password = request.form.get('confirmar_password')

    if usuario.password != password_actual:
        flash("La contraseña actual es incorrecta.", "danger")
        return redirect(url_for('inicio'))

    if not nuevo_password or nuevo_password != confirmar_password:
        flash("Las nuevas contraseñas no coinciden o están vacías.", "danger")
        return redirect(url_for('inicio'))

    usuario.password = nuevo_password
    db.session.commit()
    flash("Tu contraseña ha sido actualizada correctamente.", "success")
    return redirect(url_for('inicio'))


@app.route('/admin/usuarios/eliminar/<int:id>', methods=['POST'])
def eliminar_usuario(id):
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    user = Usuario.query.get_or_404(id)

    if user.username == session.get('user'):
        return redirect(url_for('vista_usuarios'))

    db.session.delete(user)
    db.session.commit()

    return redirect(url_for('vista_usuarios'))


# -----------------------------------------------------------------#
# MOVIMIENTOS E INVENTARIO
# -----------------------------------------------------------------#
@app.route('/api/conceptos/<int:tipo_id>', methods=['GET'])
def obtener_conceptos_por_tipo(tipo_id):
    try:
        conceptos = ConceptoMovimiento.query.filter_by(tipo_id=tipo_id).all()
        data = [{'id': c.id, 'nombre': c.nombre} for c in conceptos]
        return jsonify(data), 200
    except Exception as e:
        print(f"Error al obtener conceptos: {e}")
        return jsonify({'error': 'Error interno al consultar conceptos'}), 500


# -----------------------------------------------------------------#
# RESPALDO Y RESTAURACIÓN DE BASE DE DATOS
# -----------------------------------------------------------------#
DB_NAME = 'sumix.db'


@app.route('/admin/exportar-db')
def exportar_db():
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    try:
        db_path = os.path.join(app.root_path, 'instance', DB_NAME)
        if not os.path.exists(db_path):
            db_path = os.path.join(app.root_path, DB_NAME)

        if not os.path.exists(db_path):
            flash("No se encontró el archivo de la base de datos.", "error")
            return redirect(url_for('vista_gestion_entidades'))

        return send_file(
            db_path,
            as_attachment=True,
            download_name=f"respaldo_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
        )
    except Exception as e:
        flash(f"Error al exportar la base de datos: {str(e)}", "error")
        return redirect(url_for('vista_gestion_entidades'))


@app.route('/admin/importar-db', methods=['POST'])
def importar_db():
    if 'user' not in session or session.get('rol') != 'admin':
        return redirect(url_for('login'))

    if 'archivo_db' not in request.files:
        flash("No se seleccionó ningún archivo.", "error")
        return redirect(url_for('vista_gestion_entidades'))

    file = request.files['archivo_db']

    if file.filename == '':
        flash("No se seleccionó ningún archivo.", "error")
        return redirect(url_for('vista_gestion_entidades'))

    if file and (file.filename.endswith('.db') or file.filename.endswith('.sqlite')):
        db_path = os.path.join(app.root_path, 'instance', DB_NAME)
        if not os.path.exists(db_path):
            db_path = os.path.join(app.root_path, DB_NAME)

        db.session.remove()
        db.engine.dispose()

        file.save(db_path)
        flash("¡Base de datos restaurada con éxito! Reinicia la sesión si es necesario.", "info")
    else:
        flash("Formato de archivo no válido. Debe ser un archivo .db o .sqlite", "error")

    return redirect(url_for('vista_gestion_entidades'))


if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        if not Usuario.query.filter_by(username='admin').first():
            admin_init = Usuario(username='admin', password='1234', nombre='Cristhian Hernandez', rol='admin')
            db.session.add(admin_init)
            db.session.commit()
            print("¡Base de datos y usuario admin creados exitosamente!")

    app.run(debug=True)