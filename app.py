# app.py: las páginas de la web. Lo que habla con el banco está en mkd_api.py,
# y lo que habla con Keycloak, en auth.py.
# Cada bloque está explicado a fondo en documentacion_reto3/codigo_documentado.html.

# BLOQUE 1: PREPARACIÓN DE LA APP
import os  # leer variables del .env
from datetime import datetime, timedelta  # la hora de las tablas y la caducidad

import requests  # reconocer los errores de conexión con el banco
from dotenv import load_dotenv  # cargar el .env
from flask import Flask, flash, redirect, render_template, request, session, url_for  # la web
from flask_wtf.csrf import CSRFError, CSRFProtect  # protección CSRF
from werkzeug.middleware.proxy_fix import ProxyFix  # funcionar detrás de Apache

import auth  # nuestro archivo, el que habla con Keycloak
import mkd_api  # nuestro archivo, el que habla con el banco

load_dotenv()  # lee el archivo .env

app = Flask(__name__)

# Detrás de Apache: que la app sepa que está en /banco y que se entró por https
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

# Clave para firmar la cookie. Es un secreto: va en el .env, nunca en el código.
app.secret_key = os.getenv("FLASK_SECRET_KEY")
if not app.secret_key:
    raise RuntimeError("Falta FLASK_SECRET_KEY en el archivo .env")

# Cookie de sesión segura: nombre propio, solo por HTTPS, invisible para el
# JavaScript, no viaja en formularios de otras webs y caduca a los 15 minutos sin uso
app.config.update(
    SESSION_COOKIE_NAME="banco_sesion",
    SESSION_COOKIE_SECURE=True,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=15),
)


@app.before_request
def sesion_con_caducidad():
    session.permanent = True  # para que se le apliquen los 15 minutos


# Protección CSRF en todos los formularios
CSRFProtect(app)

# Inicio de sesión con Keycloak (OpenID Connect con PKCE)
auth.preparar(app)


# BLOQUE 2: TEXTOS EN ESPAÑOL PARA LAS TABLAS
# Si llega un código que no está aquí, se enseña tal cual.
TIPOS = {"MAIN": "Principal", "VIRTUAL": "Virtual"}
ESTADOS = {"ACTIVE": "Activa", "REVOKED": "Revocada", "BLOCKED": "Bloqueada"}


# BLOQUE 3: PÁGINA DE INICIO
@app.route("/")
def inicio():
    return render_template("inicio.html")


# BLOQUE 4: VER TARJETAS
@app.route("/tarjetas")
def tarjetas():
    lista = mkd_api.pedir("/api/v1/cards")
    hora = datetime.now().strftime("%d/%m/%Y a las %H:%M:%S")
    return render_template("tarjetas.html", tarjetas=lista, hora=hora, tipos=TIPOS, estados=ESTADOS)


# BLOQUE 5: CREAR TARJETA VIRTUAL
@app.route("/crear-tarjeta", methods=["GET", "POST"])
def crear_tarjeta():
    if request.method == "GET":
        return render_template("crear_tarjeta.html")

    # Se vuelve a comprobar todo aquí: lo que comprueba el navegador se puede saltar
    if request.form.get("confirmo") != "si":
        texto = "No se ha creado nada: falta marcar la casilla de confirmación."
        return render_template("resultado.html", titulo="Crear tarjeta", texto=texto)

    error = "Datos no válidos: el límite va de 0,01 a 4000 €, y los días de 1 a 90 si es de un solo uso o de 1 a 1095 si es permanente."
    tipo_uso = request.form.get("tipo_uso")
    try:
        limite = float(request.form.get("limite"))
        dias = int(request.form.get("dias"))
    except (TypeError, ValueError):
        return render_template("resultado.html", titulo="Crear tarjeta", texto=error)
    tipo_ok = tipo_uso in ("SINGLE_USE", "PERMANENT")
    limite_ok = 0 < limite <= 4000
    if tipo_uso == "SINGLE_USE":
        dias_max = 90
    else:
        dias_max = 1095
    dias_ok = 1 <= dias <= dias_max
    if not (tipo_ok and limite_ok and dias_ok):
        return render_template("resultado.html", titulo="Crear tarjeta", texto=error)

    nueva, motivo = mkd_api.crear_tarjeta_virtual(tipo_uso, limite, dias)
    if nueva is None:
        texto = "No se ha creado la tarjeta. " + motivo
        return render_template("resultado.html", titulo="Crear tarjeta", texto=texto)

    flash("Hecho: se ha creado la tarjeta virtual " + nueva["masked_pan"] + ".")
    return redirect(url_for("tarjetas"))


# BLOQUE 6: REVOCAR TARJETA VIRTUAL
def tarjetas_revocables():
    lista = mkd_api.pedir("/api/v1/cards")
    if lista is None:
        return None
    revocables = []
    for t in lista:
        if t["type"] == "VIRTUAL" and t["status"] == "ACTIVE":
            revocables.append(t)
    return revocables


@app.route("/revocar-tarjeta", methods=["GET", "POST"])
def revocar_tarjeta():
    revocables = tarjetas_revocables()
    if revocables is None:
        texto = "No se han podido cargar las tarjetas. Inténtalo más tarde."
        return render_template("resultado.html", titulo="Revocar tarjeta", texto=texto)

    if request.method == "GET":
        return render_template("revocar_tarjeta.html", tarjetas=revocables)

    if request.form.get("confirmo") != "si":
        texto = "No se ha revocado nada: falta marcar la casilla de confirmación."
        return render_template("resultado.html", titulo="Revocar tarjeta", texto=texto)

    # Solo se acepta el id de una de nuestras tarjetas revocables, nunca uno inventado
    id_tarjeta = request.form.get("id_tarjeta")
    valida = False
    for t in revocables:
        if t["id"] == id_tarjeta:
            valida = True
    if not valida:
        texto = "No se ha revocado nada: esa tarjeta no se puede revocar."
        return render_template("resultado.html", titulo="Revocar tarjeta", texto=texto)

    revocada, motivo = mkd_api.revocar_tarjeta_virtual(id_tarjeta)
    if revocada is None:
        texto = "No se ha revocado la tarjeta. " + motivo
        return render_template("resultado.html", titulo="Revocar tarjeta", texto=texto)

    flash("Hecho: se ha revocado la tarjeta " + revocada["masked_pan"] + ".")
    return redirect(url_for("tarjetas"))


# BLOQUE 7: VER TRANSACCIONES (500 es el máximo que da el banco)
@app.route("/transacciones")
def transacciones():
    lista = mkd_api.pedir("/api/v1/transactions?limit=500")
    hora = datetime.now().strftime("%d/%m/%Y a las %H:%M:%S")
    return render_template("transacciones.html", transacciones=lista, hora=hora)


# BLOQUE 8: VER ALERTAS
@app.route("/alertas")
def alertas():
    lista = mkd_api.pedir("/api/v1/alerts?limit=500")
    hora = datetime.now().strftime("%d/%m/%Y a las %H:%M:%S")
    return render_template("alertas.html", alertas=lista, hora=hora)


# BLOQUE 9: ERRORES
@app.errorhandler(CSRFError)
def formulario_no_valido(error):
    print("Formulario rechazado por CSRF:", error.description)
    texto = "No se ha hecho nada: el formulario ha caducado o no viene de esta página. Vuelve a abrirlo e inténtalo otra vez."
    return render_template("resultado.html", titulo="Formulario no válido", texto=texto), 400


@app.errorhandler(requests.RequestException)
def banco_no_responde(error):
    print("No se ha podido conectar con el banco:", type(error).__name__)
    return render_template("sin_conexion.html"), 503


# BLOQUE 10: INICIAR Y CERRAR SESIÓN CON KEYCLOAK
@app.route("/login")
def login():
    # Keycloak nos devolverá a /callback (con /banco delante en el servidor)
    vuelta = url_for("callback", _external=True)
    respuesta = auth.ir_a_keycloak(vuelta)
    if respuesta is None:
        texto = "No se ha podido conectar con Keycloak. Inténtalo más tarde."
        return render_template("resultado.html", titulo="Iniciar sesión", texto=texto), 503
    return respuesta


@app.route("/callback")
def callback():
    datos = auth.volver_de_keycloak()
    if datos is None:
        texto = "No se ha podido iniciar sesión. Vuelve a intentarlo desde el inicio."
        return render_template("resultado.html", titulo="Iniciar sesión", texto=texto), 400

    # Al entrar se empieza una sesión limpia: no se aprovecha nada de la anterior
    session.clear()
    session.permanent = True
    session["usuario"] = datos.get("preferred_username")
    session["nombre"] = datos.get("name") or datos.get("preferred_username")
    return redirect(url_for("inicio"))


# Solo por POST y con código CSRF: así otra web no te puede cerrar la sesión
@app.route("/logout", methods=["POST"])
def logout():
    # Primero se cierra la sesión de la app: se borra todo lo de la cookie
    session.clear()
    # Y luego la de Keycloak, que nos devolverá a la página de inicio
    vuelta = url_for("inicio", _external=True)
    respuesta = auth.salir_de_keycloak(vuelta)
    if respuesta is None:
        texto = "Has cerrado la sesión en la app, pero no se ha podido conectar con Keycloak para cerrarla también allí. Cierra el navegador para terminar."
        return render_template("resultado.html", titulo="Cerrar sesión", texto=texto), 503
    return respuesta


# BLOQUE 11: ARRANCAR EN TU ORDENADOR (en el servidor la arranca gunicorn)
if __name__ == "__main__":
    app.config["SESSION_COOKIE_SECURE"] = False  # en tu ordenador no hay https
    app.run(debug=True)