# auth.py: el único archivo que habla con Keycloak (iniciar y cerrar sesión)

import os
from urllib.parse import urlencode  # montar la dirección de salida de Keycloak

import requests  # reconocer los errores de conexión con Keycloak
from authlib.integrations.flask_client import OAuth, OAuthError  # OpenID Connect
from dotenv import load_dotenv
from flask import redirect
from joserfc.errors import JoseError  # errores al comprobar el ID token

load_dotenv()  # lee el archivo .env

# Sin estos datos no se puede iniciar sesión, así que la app ni arranca
for variable in ("KC_ISSUER", "KC_CLIENT_ID", "KC_CLIENT_SECRET"):
    if not os.getenv(variable):
        raise RuntimeError("Falta " + variable + " en el archivo .env")

# El certificado de la CA del laboratorio, para comprobar el HTTPS de Keycloak.
# Si no se pone, se usan las autoridades normales. Nunca se desactiva la comprobación.
CA_KEYCLOAK = os.getenv("KC_CA") or True
if CA_KEYCLOAK is not True and not os.path.isfile(CA_KEYCLOAK):
    raise RuntimeError("No se encuentra el archivo de KC_CA: " + CA_KEYCLOAK)

ISSUER = os.getenv("KC_ISSUER")  # https://10.11.0.78:8443/realms/dee-aed
CLIENT_ID = os.getenv("KC_CLIENT_ID")  # app-bancaria

oauth = OAuth()


def preparar(app):
    # Registra Keycloak. Las direcciones de login, de los tokens y de las claves
    # con las que firma las saca solo de su página .well-known/openid-configuration
    oauth.init_app(app)
    oauth.register(
        name="keycloak",
        client_id=CLIENT_ID,
        client_secret=os.getenv("KC_CLIENT_SECRET"),  # secreto: solo en el .env
        server_metadata_url=ISSUER + "/.well-known/openid-configuration",
        client_kwargs={
            "scope": "openid profile email",
            "code_challenge_method": "S256",  # PKCE
            "verify": CA_KEYCLOAK,
            "trust_env": False,  # que use KC_CA aunque el sistema tenga otra configuración
            "default_timeout": 10,
        },
    )


def ir_a_keycloak(vuelta):
    # Manda al navegador a la página de login de Keycloak. Authlib añade el
    # state (contra CSRF), el nonce y el reto de PKCE, y los guarda en la sesión.
    # Devuelve None si no se puede hablar con Keycloak.
    try:
        return oauth.keycloak.authorize_redirect(vuelta)
    except requests.RequestException as error:
        print("No se ha podido conectar con Keycloak:", type(error).__name__)
        return None


def volver_de_keycloak():
    # Keycloak nos devuelve un código. Aquí se cambia por los tokens (con el
    # client_secret y el code_verifier de PKCE) y se comprueba el ID token:
    # la firma (con las claves públicas de Keycloak), que lo emite nuestro Keycloak
    # (iss), que es para nuestra app (aud), que no ha caducado (exp) y el nonce.
    # Devuelve los datos del usuario, o None si algo no cuadra.
    comprobar = {
        "iss": {"essential": True, "value": ISSUER},
        "aud": {"essential": True, "value": CLIENT_ID},
    }
    try:
        token = oauth.keycloak.authorize_access_token(claims_options=comprobar)
    except (OAuthError, JoseError, requests.RequestException) as error:
        print("No se ha podido iniciar sesión:", type(error).__name__, error)
        return None
    return token["userinfo"]


def direccion_de_salida(vuelta):
    # La dirección para cerrar la sesión en Keycloak. Como no guardamos el ID token,
    # Keycloak pide confirmarlo, y luego te devuelve a "vuelta", que tiene que estar
    # apuntada en el cliente (Valid post logout redirect URIs).
    # Devuelve None si no se puede hablar con Keycloak.
    try:
        salida = oauth.keycloak.load_server_metadata()["end_session_endpoint"]
    except requests.RequestException as error:
        print("No se ha podido conectar con Keycloak:", type(error).__name__)
        return None
    datos = {"client_id": CLIENT_ID, "post_logout_redirect_uri": vuelta}
    return salida + "?" + urlencode(datos)


def salir_de_keycloak(vuelta):
    # Cierra la sesión en Keycloak, para que no te deje volver a entrar sin contraseña.
    # Devuelve None si no se puede hablar con Keycloak.
    direccion = direccion_de_salida(vuelta)
    if direccion is None:
        return None
    return redirect(direccion)