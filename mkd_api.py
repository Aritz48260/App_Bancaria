# mkd_api.py: el único archivo que habla con la API del banco

import os
from dotenv import load_dotenv
import requests

load_dotenv()

BASE_URL = os.getenv("MKD_BASE_URL", "https://banco.passerlabs.com")
CLIENT_ID = os.getenv("MKD_CLIENT_ID")
CLIENT_SECRET = os.getenv("MKD_CLIENT_SECRET")


def obtener_token():
    # Lo mismo que el ejemplo de la doc: un POST con client_id y client_secret
    datos = {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}
    respuesta = requests.post(BASE_URL + "/api/v1/auth/token", json=datos, timeout=10)
    if respuesta.status_code != 200:
        print("El banco ha contestado con el código", respuesta.status_code)
        return None
    return respuesta.json()["access_token"]


def pedir(ruta):
    # Tipo 2: pedirle algo al banco enseñando la pulsera (el token)
    token = obtener_token()
    if token is None:
        return None
    cabeceras = {"Authorization": "Bearer " + token}
    respuesta = requests.get(BASE_URL + ruta, headers=cabeceras, timeout=10)
    if respuesta.status_code != 200:
        print("El banco ha contestado con el código", respuesta.status_code)
        return None
    return respuesta.json()


# Esto solo se ejecuta si lanzas este archivo a mano, para probar
if __name__ == "__main__":
    print("Probando la conexión con", BASE_URL)
    token = obtener_token()
    if token:
        print("¡Token conseguido! La conexión con el banco funciona.")