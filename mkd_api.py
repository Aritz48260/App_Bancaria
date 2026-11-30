# mkd_api.py: el único archivo que habla con la API del banco
# Cada función es una operación de la API, con el mismo nombre y en el mismo
# orden que en su documentación (sandbox-public).

import os
from dotenv import load_dotenv
import requests

load_dotenv()

BASE_URL = os.getenv("MKD_BASE_URL", "https://banco.passerlabs.com")
CLIENT_ID = os.getenv("MKD_CLIENT_ID")
CLIENT_SECRET = os.getenv("MKD_CLIENT_SECRET")


# Emitir token de acceso
def emitir_token_de_acceso():
    # Lo mismo que el ejemplo de la doc: un POST con client_id y client_secret
    datos = {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}
    respuesta = requests.post(BASE_URL + "/api/v1/auth/token", json=datos, timeout=10)
    if respuesta.status_code != 200:
        print("El banco ha contestado con el código", respuesta.status_code)
        return None
    return respuesta.json()["access_token"]


def pedir(ruta):
    # Tipo 2: pedirle algo al banco enseñando la pulsera (el token)
    token = emitir_token_de_acceso()
    if token is None:
        return None
    cabeceras = {"Authorization": "Bearer " + token}
    respuesta = requests.get(BASE_URL + ruta, headers=cabeceras, timeout=10)
    if respuesta.status_code != 200:
        print("El banco ha contestado con el código", respuesta.status_code)
        return None
    return respuesta.json()


# Consultar identidad del grupo
def consultar_identidad_del_grupo():
    return pedir("/api/v1/auth/me")


# Listar tarjetas
def listar_tarjetas():
    return pedir("/api/v1/cards")


# Consultar tarjeta
def consultar_tarjeta(id_tarjeta):
    return pedir("/api/v1/cards/" + id_tarjeta)


# Crear tarjeta virtual
def crear_tarjeta_virtual(tipo_uso, limite, dias):
    # Devuelve dos cosas: (la tarjeta nueva, None) si sale bien,
    # o (None, el motivo) si no se ha podido crear
    token = emitir_token_de_acceso()
    if token is None:
        return None, "No se ha podido conectar con el banco. Inténtalo más tarde."
    respuesta = requests.post(
        BASE_URL + "/api/v1/cards/virtual",
        headers={
            "Authorization": "Bearer " + token
        },
        json={
            "usage_type": tipo_uso,
            "limit": limite,
            "expires_in_days": dias
        },
        timeout=10
    )
    if respuesta.status_code == 201:
        return respuesta.json(), None
    print("El banco ha contestado con el código", respuesta.status_code, respuesta.text)
    # 409: el banco dice que no por una de sus normas, y nos dice cuál
    if respuesta.status_code == 409:
        return None, "El banco no lo permite: " + respuesta.json()["detail"]
    return None, "El banco ha dado un error. Inténtalo más tarde."


# Autorizar transacción
def autorizar_transaccion(id_tarjeta, importe, comercio, pais, mcc):
    # Una compra de prueba con una tarjeta virtual: un POST con el importe y el comercio.
    # Devuelve (la transacción que ha creado el banco, None) si sale bien, o (None, el motivo)
    token = emitir_token_de_acceso()
    if token is None:
        return None, "No se ha podido conectar con el banco. Inténtalo más tarde."
    respuesta = requests.post(
        BASE_URL + "/api/v1/cards/" + id_tarjeta + "/authorize",
        headers={
            "Authorization": "Bearer " + token
        },
        json={
            "amount": importe,
            "merchant_name": comercio,
            "merchant_country": pais,
            "mcc": mcc
        },
        timeout=10
    )
    if respuesta.status_code == 201:
        return respuesta.json(), None
    print("El banco ha contestado con el código", respuesta.status_code, respuesta.text)
    if respuesta.status_code == 409:
        return None, "El banco no lo permite: " + respuesta.json()["detail"]
    return None, "El banco ha dado un error. Inténtalo más tarde."


# Revocar tarjeta virtual
def revocar_tarjeta_virtual(id_tarjeta):
    # El ejemplo del manual: un POST a la dirección de la tarjeta, sin datos.
    # Devuelve (la tarjeta revocada, None) si sale bien, o (None, el motivo)
    token = emitir_token_de_acceso()
    if token is None:
        return None, "No se ha podido conectar con el banco. Inténtalo más tarde."
    respuesta = requests.post(
        BASE_URL + "/api/v1/cards/" + id_tarjeta + "/revoke",
        headers={
            "Authorization": "Bearer " + token
        },
        timeout=10
    )
    if respuesta.status_code == 200:
        return respuesta.json(), None
    print("El banco ha contestado con el código", respuesta.status_code, respuesta.text)
    if respuesta.status_code == 409:
        return None, "El banco no lo permite: " + respuesta.json()["detail"]
    return None, "El banco ha dado un error. Inténtalo más tarde."


# Solicitar desbloqueo de tarjeta
def solicitar_desbloqueo_de_tarjeta(id_tarjeta, motivo):
    # Un POST a la dirección de la tarjeta, con el motivo (reason). El banco no la desbloquea
    # al momento: crea una alerta para que la revise un administrador.
    # Devuelve (la alerta creada, None) si sale bien, o (None, el motivo del fallo)
    token = emitir_token_de_acceso()
    if token is None:
        return None, "No se ha podido conectar con el banco. Inténtalo más tarde."
    respuesta = requests.post(
        BASE_URL + "/api/v1/cards/" + id_tarjeta + "/unblock-requests",
        headers={
            "Authorization": "Bearer " + token
        },
        json={
            "reason": motivo
        },
        timeout=10
    )
    if respuesta.status_code == 201:
        return respuesta.json(), None
    print("El banco ha contestado con el código", respuesta.status_code, respuesta.text)
    if respuesta.status_code == 409:
        return None, "El banco no lo permite: " + respuesta.json()["detail"]
    return None, "El banco ha dado un error. Inténtalo más tarde."


# Listar transacciones (500 es el máximo que da el banco)
def listar_transacciones():
    return pedir("/api/v1/transactions?limit=500")


# Consultar transacción
def consultar_transaccion(id_transaccion):
    return pedir("/api/v1/transactions/" + id_transaccion)


# Listar alertas (500 es el máximo que da el banco)
def listar_alertas():
    return pedir("/api/v1/alerts?limit=500")


# Consultar alerta
def consultar_alerta(id_alerta):
    return pedir("/api/v1/alerts/" + id_alerta)


# Confirmar alerta
def confirmar_alerta(id_alerta):
    # Un POST a la dirección de la alerta, sin datos: le dice al banco que la hemos revisado.
    # Devuelve (la alerta confirmada, None) si sale bien, o (None, el motivo)
    token = emitir_token_de_acceso()
    if token is None:
        return None, "No se ha podido conectar con el banco. Inténtalo más tarde."
    respuesta = requests.post(
        BASE_URL + "/api/v1/alerts/" + id_alerta + "/acknowledge",
        headers={
            "Authorization": "Bearer " + token
        },
        timeout=10
    )
    if respuesta.status_code == 200:
        return respuesta.json(), None
    print("El banco ha contestado con el código", respuesta.status_code, respuesta.text)
    if respuesta.status_code == 409:
        return None, "El banco no lo permite: " + respuesta.json()["detail"]
    return None, "El banco ha dado un error. Inténtalo más tarde."


# PRUEBA: solo sirve para comprobar rápido la conexión con el banco (py mkd_api.py).
# La app no lo necesita. Se quita antes de la entrega final.
if __name__ == "__main__":
    print("Probando la conexión con", BASE_URL)
    token = emitir_token_de_acceso()
    if token:
        print("¡Token conseguido! La conexión con el banco funciona.")
 