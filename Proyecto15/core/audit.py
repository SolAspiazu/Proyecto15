import streamlit as st
from datetime import datetime
from database.connection import get_conn
from utils.date_utils import to_db_date

def registrar_cambio(pedido_id, campo, valor_anterior, valor_nuevo, origen):
    # Si no hay cambio real, no hacemos nada
    if str(valor_anterior) == str(valor_nuevo):
        return

    # =====================================================
    # 🔥 DETECCIÓN DINÁMICA DEL DEPARTAMENTO (KOXKA)
    # =====================================================
    if origen in ["comercial_otc_update", "manual", "update"]:
        campo_lower = str(campo).lower()
        
        if "cliente" in campo_lower:
            origen = "Comercial"
        elif "compromiso" in campo_lower:
            origen = "Planificación"
        elif "carga" in campo_lower or "entrega" in campo_lower:
            origen = "Planificación"
        else:
            origen = "Sistema"
    
    elif str(origen).lower() == "comercial":
        origen = "Comercial"
    elif str(origen).lower() == "otc":
        origen = "OTC"
    elif str(origen).lower() in ["planificacion", "planeacion", "planificaciòn"]:
        origen = "Planificación"

    # =====================================================
    # CONTINÚA TU LOGÍSTICA NORMAL DE GUARDADO
    # =====================================================
    fecha = datetime.now().replace(microsecond=0)
    fecha_iso_perfecta = fecha.strftime("%Y-%m-%d %H:%M:%S")

    cambio = {
        "pedido": pedido_id,
        "campo": campo,
        "antes": valor_anterior,
        "despues": valor_nuevo,
        "origen": origen,
        "fecha": fecha_iso_perfecta
    }

    if "historial_cambios" not in st.session_state:
        st.session_state.historial_cambios = []
    st.session_state.historial_cambios.append(cambio)

    try:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO historial
            (pedido, campo, antes, despues, origen, fecha)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            pedido_id,
            campo,
            str(valor_anterior),
            str(valor_nuevo),
            origen,
            fecha_iso_perfecta
        ))
        conn.commit()
        conn.close()
        
        # =====================================================
        # 🚨 NUEVO: DISPARAR ALERTA AUTOMÁTICAMENTE
        # =====================================================
        # Si el cambio es de un departamento clave, lanzamos la alerta
        if origen in ["Comercial", "Planificación"]:
            from services.alertas_service import crear_alerta_manual
            
            mensaje = f"⚠️ Cambio en {campo}: {valor_anterior} → {valor_nuevo}"
            crear_alerta_manual(pedido_id, mensaje, origen)

    except Exception as e:
        st.error(f"Error al registrar en historial: {e}")