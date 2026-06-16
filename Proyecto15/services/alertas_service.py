import pandas as pd
import streamlit as st
import sqlite3
from datetime import datetime
from database.connection import get_conn  # Conexión nativa de KOXKA
from core.audit import registrar_cambio

# =========================================================
# 1. GESTIÓN UNIFICADA DE ALERTAS EN BASE DE DATOS (SQLITE)
# =========================================================

def crear_alerta_manual(pedido, mensaje, tipo):
    """Guarda una alerta manual físicamente en la Base de Datos SQLite."""
    from core.app_context import notificar_alerta_global  # Importación local
    alert_id = f"manual_{tipo}_{pedido}_{datetime.now().timestamp()}".replace(".", "")
    notificar_alerta_global()
    _insertar_alerta_en_db(alert_id, pedido, mensaje, tipo)


def _insertar_alerta_en_db(alert_id, pedido, mensaje, tipo):
    conn = get_conn()
    cursor = conn.cursor()
    try:
        # Verifica si ya existe antes de hacer nada
        cursor.execute("SELECT 1 FROM alertas_db WHERE id = ?", (alert_id,))
        if cursor.fetchone() is None:
            # Si no existe, inserta
            cursor.execute("""
                INSERT INTO alertas_db (id, pedido, mensaje, tipo, estado, fecha)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (alert_id, pedido, mensaje, tipo, "activa", datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
            conn.commit()
    except Exception as e:
        print(f"Error al insertar: {e}")
    finally:
        conn.close()

def contar_alertas():
    total_activas = 0
    conn = get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT COUNT(*) FROM alertas_db WHERE estado = 'activa'")
        total_activas = cursor.fetchone()[0]
    except Exception as e:
        total_activas = 0
    finally:
        conn.close()
    return total_activas

def alertas_activas():
    alertas_db = []
    conn = get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT id, pedido, mensaje, tipo, estado, fecha FROM alertas_db WHERE estado = 'activa'")
        filas = cursor.fetchall()
        for f in filas:
            alertas_db.append({
                "id": f[0], "pedido": f[1], "mensaje": f[2],
                "tipo": f[3], "estado": f[4], "fecha": f[5]
            })
    except Exception:
        pass
    finally:
        conn.close()
    return alertas_db

def marcar_alerta_leida(alerta_id):
    from core.app_context import notificar_alerta_global  # Importación local
    conn = get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("UPDATE alertas_db SET estado = 'leida' WHERE id = ?", (alerta_id,))
        conn.commit()
    except Exception as e:
        print(f"Error al marcar alerta como leída en la BD: {e}")
    finally:
        conn.close()

    if "alertas_leidas" not in st.session_state:
        st.session_state["alertas_leidas"] = []
    if alerta_id not in st.session_state["alertas_leidas"]:
        st.session_state["alertas_leidas"].append(alerta_id)
        
    st.session_state["last_alert_update"] = datetime.now()
    notificar_alerta_global()

# =========================================================
# 2. DETECCIÓN Y LÓGICA DEL ERP BAAN
# =========================================================

def hay_cambios_erp(viejos, nuevos_pedidos):
    mapa_viejos = {p["id"]: p for p in viejos}
    for nuevo in nuevos_pedidos:
        viejo = mapa_viejos.get(nuevo["id"])
        if viejo:
            if str(viejo.get("fecha_compromiso")) != str(nuevo.get("fecha_compromiso")): return True
            if str(viejo.get("fecha_entrada")) != str(nuevo.get("fecha_entrada")): return True
            if str(viejo.get("fecha_calculada")) != str(nuevo.get("fecha_calculada")): return True
            if str(viejo.get("carga")).strip().upper() != str(nuevo.get("carga")).strip().upper(): return True
    return False

def detectar_cambios_erp(viejos, nuevos_pedidos):
    mapa_viejos = {p["id"]: p for p in viejos}
    viejos_ids = {p["id"] for p in viejos}
    nuevos_detectados = []
    actualizados_detectados = []

    for nuevo in nuevos_pedidos:
        pedido_id = nuevo["id"]
        if pedido_id not in viejos_ids:
            nuevos_detectados.append({"pedido": pedido_id, "cliente": nuevo.get("cliente", "Desconocido"), "tipo_alerta": "Comercial (Nuevo Pedido)"})
            continue
        viejo = mapa_viejos.get(pedido_id)
        if viejo:
            cambios = []
            for campo in ["fecha_compromiso", "fecha_cliente"]:
                if str(viejo.get(campo)).strip().upper() != str(nuevo.get(campo)).strip().upper():
                    cambios.append({"campo": campo, "antes": viejo.get(campo), "despues": nuevo.get(campo), "destino": "Planeación" if campo == "fecha_compromiso" else "Comercial"})
            if cambios:
                actualizados_detectados.append({"pedido": pedido_id, "cambios": cambios})
    return {"nuevos": nuevos_detectados, "actualizados": actualizados_detectados}

def construir_alertas_erp(resumen_erp):
    from core.app_context import notificar_alerta_global
    
    # 1. Nuevos pedidos
    for p_nuevo in resumen_erp.get("nuevos", []):
        _insertar_alerta_en_db(f"alerta_nuevo_{p_nuevo['pedido']}", p_nuevo['pedido'], f"📦 Nuevo pedido: {p_nuevo['cliente']}", "Comercial")

    # 2. Actualizaciones (Aquí está la clave)
    for p_act in resumen_erp.get("actualizados", []):
        for c in p_act["cambios"]:
            # Usamos pedido + campo + valor_despues. 
            # Esto será SIEMPRE igual para este cambio específico.
            despues_str = str(c["despues"]).replace(" ", "_")
            alert_id = f"alerta_{p_act['pedido']}_{c['campo']}_{despues_str}"
            
            antes_limpio = str(c["antes"]).split(" ")[0] if c["antes"] else ""
            despues_limpio = str(c["despues"]).split(" ")[0] if c["despues"] else ""
            
            # Insertamos usando el ID único y constante
            _insertar_alerta_en_db(
                alert_id, 
                p_act['pedido'], 
                f"⚠️ Cambio en {c['campo'].replace('_', ' ').capitalize()}: {antes_limpio} → {despues_limpio}", 
                c["destino"]
            )
            
    if resumen_erp.get("nuevos") or resumen_erp.get("actualizados"):
        notificar_alerta_global()
    return alertas_activas()

def marcar_todas_las_alertas_como_leidas(tipo_departamento=None):
    from core.app_context import notificar_alerta_global  # Importación local
    conn = get_conn()
    cursor = conn.cursor()
    try:
        if tipo_departamento:
            cursor.execute("UPDATE alertas_db SET estado = 'leido' WHERE tipo = ? AND (estado != 'leido' OR estado IS NULL)", (tipo_departamento,))
        else:
            cursor.execute("UPDATE alertas_db SET estado = 'leido' WHERE estado != 'leido' OR estado IS NULL")
        conn.commit()
        notificar_alerta_global()
    except Exception as e:
        print(f"Error al marcar todas las alertas como leídas: {e}")