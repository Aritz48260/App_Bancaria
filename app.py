# app.py: las páginas de la web. Lo que habla con el banco está en mkd_api.py,
# y lo que habla con Keycloak, en auth.py.
# Cada bloque está explicado a fondo en documentacion_reto3/codigo_documentado.html.

# BLOQUE 1: PREPARACIÓN DE LA APP
import logging  # el registro de seguridad
import os  # leer variables del .env
import time  # el tope de 1 hora de la sesión
from datetime import datetime, timedelta  # la hora de las tablas y la caducidad
from urllib.parse import urlsplit  # sacar la dirección de Keycloak para la CSP

import requests  # reconocer los errores de conexión con el banco
from dotenv import load_dotenv  # cargar el .env
from flask import Flask, flash, make_response, redirect, render_template, request, session, url_for  # la web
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
# JavaScript, no viaja en formularios de otras webs y caduca a los 15 minutos sin uso.
# Además solo viaja a /banco. Las cookies no separan por puerto: sin esto, el navegador también
# se la mandaría a todo lo demás que haya en la 10.11.0.78, como Keycloak (8443) u otra app
app.config.update(
    SESSION_COOKIE_NAME="banco_sesion",
    SESSION_COOKIE_SECURE=True,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_PATH="/banco",
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=15),
)


# Registro de seguridad (técnico, apartado 5): accesos denegados, entradas y salidas, y operaciones
# de gestión, con fecha, usuario, rol, IP, acción y resultado. Nunca tokens, secretos ni números de
# tarjeta completos. Va a un archivo que solo puede leer quien arranca la app, y también a la terminal.
ARCHIVO_REGISTRO = os.getenv("REGISTRO_SEGURIDAD", "seguridad.log")
registro = logging.getLogger("seguridad")
registro.setLevel(logging.INFO)
registro.propagate = False  # que cada línea salga una sola vez
formato = logging.Formatter("%(asctime)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
for manejador in (logging.FileHandler(ARCHIVO_REGISTRO, encoding="utf-8"), logging.StreamHandler()):
    manejador.setFormatter(formato)
    registro.addHandler(manejador)
os.chmod(ARCHIVO_REGISTRO, 0o600)  # solo lo puede leer y escribir su dueño


def registrar(resultado, detalle="", usuario=None):
    # Una línea por evento. Lo que puede venir del usuario va con repr(): así un salto de línea
    # sale escrito como \n y nadie puede colar una línea falsa en el registro
    if usuario is None:
        usuario = session.get("usuario")
    registro.info("usuario=%s rol=%s ip=%s accion=%s resultado=%s detalle=%s",
                  repr(usuario), session.get("rol"), request.remote_addr,
                  repr(request.method + " " + request.path), resultado, repr(detalle))


# Tope absoluto: 1 hora desde que entras, aunque estés usando la app. Después hay que volver
# a entrar, y así el rol se lee otra vez de Keycloak
TOPE_SESION = 60 * 60


@app.before_request
def sesion_con_caducidad():
    session.permanent = True  # para que se le apliquen los 15 minutos
    if "usuario" in session and time.time() - session.get("entrada", 0) > TOPE_SESION:
        registrar("CADUCADA", "1 hora desde que entró")
        session.clear()


# Sin sesión no se ve ninguna página, salvo las del login: se deniega por defecto.
# "static" (el CSS y la música) también pasa: no tiene nada privado y lo usan todas las páginas
PUBLICAS = ("login", "callback", "static")
# Segunda cookie, sin datos: solo dice "aquí hubo una sesión", para poder avisar de que ha caducado
AVISO = "banco_habia_sesion"


# Va antes que CSRFProtect: sin sesión se avisa de eso, y no de un error de formulario
@app.before_request
def exigir_sesion():
    if request.endpoint in PUBLICAS or "usuario" in session:
        return None  # puede pasar
    # Sin sesión, el inicio es directamente el login de Keycloak
    if request.endpoint == "inicio":
        return redirect(url_for("login"))
    registrar("DENEGADO", "sin sesión")
    if request.cookies.get(AVISO):
        texto = "Tu sesión ha caducado: 15 minutos sin usar la app, o 1 hora desde que entraste. Vuelve a iniciar sesión."
    else:
        texto = "Para ver esto tienes que iniciar sesión."
    respuesta = make_response(render_template("sin_sesion.html", texto=texto), 401)
    respuesta.delete_cookie(AVISO, path=app.config["SESSION_COOKIE_PATH"])  # el aviso de sesión caducada sale una sola vez
    return respuesta


# Lo que puede abrir el rol consulta: solo mirar. Todo lo demás (lo que cambia algo en el banco)
# es solo para gestion, también lo que se añada en el futuro: se deniega por defecto
PARA_CONSULTA = ("inicio", "consultar_identidad_del_grupo", "listar_tarjetas", "consultar_tarjeta",
                 "listar_transacciones", "consultar_transaccion", "listar_alertas", "consultar_alerta")


# Va después de exigir_sesion y antes que CSRFProtect: así consulta recibe "sin permiso"
# aunque mande el formulario a mano. Ocultar el enlace no basta, esto es lo que protege.
@app.before_request
def exigir_rol():
    rol = session.get("rol")
    if request.endpoint in PUBLICAS or request.endpoint == "logout":
        return None  # entrar, salir y cargar el CSS siempre se puede
    if rol == "gestion" or (rol == "consulta" and request.endpoint in PARA_CONSULTA):
        return None  # puede pasar
    registrar("DENEGADO", "su rol no lo permite")
    texto = "No tienes permiso para esto: solo lo puede hacer el rol gestion. No se ha hecho nada."
    return render_template("resultado.html", titulo="Sin permiso", texto=texto), 403


# Protección CSRF en todos los formularios
CSRFProtect(app)

# Inicio de sesión con Keycloak (OpenID Connect con PKCE)
auth.preparar(app)

# La dirección de Keycloak (https://10.11.0.78:8443): el formulario de cerrar sesión acaba allí
partes = urlsplit(auth.ISSUER)
KEYCLOAK = partes.scheme + "://" + partes.netloc


# Cabeceras de seguridad en todas las respuestas:
# - CSP: solo se carga lo nuestro, nadie nos puede meter en un iframe (frame-ancestors) y los
#   formularios solo van a la app o a Keycloak
# - X-Frame-Options: lo mismo que frame-ancestors, para navegadores viejos
# - nosniff: el navegador no intenta adivinar el tipo de un archivo
# - Referrer-Policy: nuestras direcciones no se mandan a otras webs
@app.after_request
def cabeceras_de_seguridad(respuesta):
    respuesta.headers["Content-Security-Policy"] = ("default-src 'self'; frame-ancestors 'none'; "
                                                     "form-action 'self' " + KEYCLOAK + "; base-uri 'none'")
    respuesta.headers["X-Frame-Options"] = "DENY"
    respuesta.headers["X-Content-Type-Options"] = "nosniff"
    respuesta.headers["Referrer-Policy"] = "same-origin"
    return respuesta


# Las operaciones de gestión acaban todas igual: si salen bien, vuelven a su lista (302), y si no,
# enseñan por qué. Así se apuntan todas aquí, también las que se añadan. Los 400, 401 y 403 no,
# porque ya los apuntan el CSRF, exigir_sesion y exigir_rol
OPERACIONES = ("crear_tarjeta_virtual", "revocar_tarjeta_virtual", "solicitar_desbloqueo_de_tarjeta",
               "autorizar_transaccion", "confirmar_alerta")


@app.after_request
def registrar_operaciones(respuesta):
    codigo = respuesta.status_code
    if request.method == "POST" and request.endpoint in OPERACIONES and codigo not in (400, 401, 403):
        if codigo == 302:
            resultado = "HECHO"
        else:
            resultado = "NO HECHO (" + str(codigo) + ")"
        # La tarjeta o la alerta elegida: es su referencia, no el número de la tarjeta
        elegida = request.form.get("id_tarjeta") or request.form.get("id_alerta") or ""
        registrar(resultado, elegida)
    return respuesta


# BLOQUE 2: TEXTOS EN ESPAÑOL PARA LAS TABLAS
# Si llega un código que no está aquí, se enseña tal cual.
TIPOS = {"MAIN": "Principal", "VIRTUAL": "Virtual"}
ESTADOS = {"ACTIVE": "Activa", "REVOKED": "Revocada", "BLOCKED": "Bloqueada"}
# Lo que dejan hacer las credenciales del banco que usa el servidor
PERMISOS = {"cards:read": "ver tarjetas", "cards:write": "hacer operaciones con tarjetas",
            "transactions:read": "ver transacciones", "alerts:read": "ver alertas",
            "alerts:write": "confirmar alertas"}


# BLOQUE 3: PÁGINA DE INICIO Y CONSULTAR IDENTIDAD DEL GRUPO
@app.route("/")
def inicio():
    return render_template("inicio.html")


# El grupo al que pertenecen las credenciales del banco del servidor: la app solo ve lo suyo
@app.route("/consultar-identidad-del-grupo")
def consultar_identidad_del_grupo():
    datos = mkd_api.consultar_identidad_del_grupo()
    hora = datetime.now().strftime("%d/%m/%Y a las %H:%M:%S")
    return render_template("consultar_identidad_del_grupo.html", g=datos, hora=hora, permisos=PERMISOS)


# BLOQUE 4: LISTAR TARJETAS Y CONSULTAR TARJETA
@app.route("/listar-tarjetas")
def listar_tarjetas():
    lista = mkd_api.listar_tarjetas()
    hora = datetime.now().strftime("%d/%m/%Y a las %H:%M:%S")
    return render_template("listar_tarjetas.html", tarjetas=lista, hora=hora, tipos=TIPOS, estados=ESTADOS)


# Una sola tarjeta, con todos sus datos. El id va en la dirección y se puede
# cambiar a mano: <uuid:...> solo deja pasar un id con el formato del banco
# (si no, 404 sin preguntar al banco), y el banco solo da tarjetas de nuestro grupo.
@app.route("/consultar-tarjeta/<uuid:id_tarjeta>")
def consultar_tarjeta(id_tarjeta):
    datos = mkd_api.consultar_tarjeta(str(id_tarjeta))
    if datos is None:
        texto = "No se ha podido cargar esa tarjeta: no existe, no es de tu grupo o el banco ha dado un error."
        return render_template("resultado.html", titulo="Consultar tarjeta", texto=texto), 404
    hora = datetime.now().strftime("%d/%m/%Y a las %H:%M:%S")
    return render_template("consultar_tarjeta.html", t=datos, id_tarjeta=id_tarjeta, hora=hora, tipos=TIPOS, estados=ESTADOS)


# BLOQUE 5: CREAR TARJETA VIRTUAL
@app.route("/crear-tarjeta-virtual", methods=["GET", "POST"])
def crear_tarjeta_virtual():
    if request.method == "GET":
        return render_template("crear_tarjeta_virtual.html")

    # Se vuelve a comprobar todo aquí: lo que comprueba el navegador se puede saltar
    if request.form.get("confirmo") != "si":
        texto = "No se ha creado nada: falta marcar la casilla de confirmación."
        return render_template("resultado.html", titulo="Crear tarjeta virtual", texto=texto)

    error = "Datos no válidos: el límite va de 0,01 a 4000 €, y los días de 1 a 90 si es de un solo uso o de 1 a 1095 si es permanente."
    tipo_uso = request.form.get("tipo_uso")
    try:
        limite = float(request.form.get("limite"))
        dias = int(request.form.get("dias"))
    except (TypeError, ValueError):
        return render_template("resultado.html", titulo="Crear tarjeta virtual", texto=error)
    tipo_ok = tipo_uso in ("SINGLE_USE", "PERMANENT")
    limite_ok = 0 < limite <= 4000
    dias_max = 90 if tipo_uso == "SINGLE_USE" else 1095
    dias_ok = 1 <= dias <= dias_max
    if not (tipo_ok and limite_ok and dias_ok):
        return render_template("resultado.html", titulo="Crear tarjeta virtual", texto=error)

    nueva, motivo = mkd_api.crear_tarjeta_virtual(tipo_uso, limite, dias)
    if nueva is None:
        texto = "No se ha creado la tarjeta. " + motivo
        return render_template("resultado.html", titulo="Crear tarjeta virtual", texto=texto)

    flash("Hecho: se ha creado la tarjeta virtual " + nueva["masked_pan"] + ".")
    return redirect(url_for("listar_tarjetas"))


# BLOQUE 6: REVOCAR TARJETA VIRTUAL Y SOLICITAR DESBLOQUEO DE TARJETA
# Las tarjetas virtuales activas: las únicas que se pueden revocar o usar para una compra
def tarjetas_virtuales_activas():
    lista = mkd_api.listar_tarjetas()
    if lista is None:
        return None
    activas = []
    for t in lista:
        if t["type"] == "VIRTUAL" and t["status"] == "ACTIVE":
            activas.append(t)
    return activas


@app.route("/revocar-tarjeta-virtual", methods=["GET", "POST"])
def revocar_tarjeta_virtual():
    revocables = tarjetas_virtuales_activas()
    if revocables is None:
        texto = "No se han podido cargar las tarjetas. Inténtalo más tarde."
        return render_template("resultado.html", titulo="Revocar tarjeta virtual", texto=texto)

    if request.method == "GET":
        return render_template("revocar_tarjeta_virtual.html", tarjetas=revocables)

    if request.form.get("confirmo") != "si":
        texto = "No se ha revocado nada: falta marcar la casilla de confirmación."
        return render_template("resultado.html", titulo="Revocar tarjeta virtual", texto=texto)

    # Solo se acepta el id de una de nuestras tarjetas revocables, nunca uno inventado
    id_tarjeta = request.form.get("id_tarjeta")
    if id_tarjeta not in [t["id"] for t in revocables]:
        texto = "No se ha revocado nada: esa tarjeta no se puede revocar."
        return render_template("resultado.html", titulo="Revocar tarjeta virtual", texto=texto)

    revocada, motivo = mkd_api.revocar_tarjeta_virtual(id_tarjeta)
    if revocada is None:
        texto = "No se ha revocado la tarjeta. " + motivo
        return render_template("resultado.html", titulo="Revocar tarjeta virtual", texto=texto)

    flash("Hecho: se ha revocado la tarjeta " + revocada["masked_pan"] + ".")
    return redirect(url_for("listar_tarjetas"))


# La tarjeta principal (la de tipo MAIN), tal cual la acaba de mandar el banco
def tarjeta_principal():
    lista = mkd_api.listar_tarjetas()
    if lista is None:
        return None
    for t in lista:
        if t["type"] == "MAIN":
            return t
    return None


# Pedir que revisen la tarjeta principal bloqueada. Según la documentación, el banco no la
# desbloquea al momento: crea una alerta para que la revise un administrador.
@app.route("/solicitar-desbloqueo-de-tarjeta", methods=["GET", "POST"])
def solicitar_desbloqueo_de_tarjeta():
    principal = tarjeta_principal()
    if principal is None:
        texto = "No se ha podido cargar la tarjeta principal. Inténtalo más tarde."
        return render_template("resultado.html", titulo="Solicitar desbloqueo de tarjeta", texto=texto)

    if request.method == "GET":
        return render_template("solicitar_desbloqueo_de_tarjeta.html", t=principal, estados=ESTADOS)

    # La documentación dice que es para una tarjeta bloqueada: si no lo está, no se pide nada
    if principal["status"] != "BLOCKED":
        texto = "No se ha pedido nada: tu tarjeta principal no está bloqueada."
        return render_template("resultado.html", titulo="Solicitar desbloqueo de tarjeta", texto=texto)

    if request.form.get("confirmo") != "si":
        texto = "No se ha pedido nada: falta marcar la casilla de confirmación."
        return render_template("resultado.html", titulo="Solicitar desbloqueo de tarjeta", texto=texto)

    # Como pide la documentación: un motivo de 3 a 280 caracteres
    motivo = (request.form.get("motivo") or "").strip()
    if not 3 <= len(motivo) <= 280:
        texto = "No se ha pedido nada: el motivo tiene que tener de 3 a 280 caracteres."
        return render_template("resultado.html", titulo="Solicitar desbloqueo de tarjeta", texto=texto)

    # Del formulario solo se coge el motivo: la tarjeta es siempre la principal que acaba
    # de dar el banco, así que no se puede colar otra
    alerta, motivo_fallo = mkd_api.solicitar_desbloqueo_de_tarjeta(principal["id"], motivo)
    if alerta is None:
        texto = "No se ha enviado la solicitud. " + motivo_fallo
        return render_template("resultado.html", titulo="Solicitar desbloqueo de tarjeta", texto=texto)

    # La solicitud es una alerta nueva: se vuelve a pedir la lista de alertas al banco y ahí sale
    flash("Hecho: el banco ha creado la alerta «" + alerta["title"] + "» para revisar la tarjeta "
          + principal["masked_pan"] + ". Sigue bloqueada hasta que la revisen.")
    return redirect(url_for("listar_alertas"))


# BLOQUE 7: LISTAR TRANSACCIONES, CONSULTAR TRANSACCIÓN Y AUTORIZAR TRANSACCIÓN
@app.route("/listar-transacciones")
def listar_transacciones():
    lista = mkd_api.listar_transacciones()
    hora = datetime.now().strftime("%d/%m/%Y a las %H:%M:%S")
    return render_template("listar_transacciones.html", transacciones=lista, hora=hora)


# Una sola transacción, con todos sus datos. El id se comprueba igual que el de una tarjeta.
@app.route("/consultar-transaccion/<uuid:id_transaccion>")
def consultar_transaccion(id_transaccion):
    datos = mkd_api.consultar_transaccion(str(id_transaccion))
    if datos is None:
        texto = "No se ha podido cargar esa transacción: no existe, no es de tu grupo o el banco ha dado un error."
        return render_template("resultado.html", titulo="Consultar transacción", texto=texto), 404
    hora = datetime.now().strftime("%d/%m/%Y a las %H:%M:%S")
    return render_template("consultar_transaccion.html", t=datos, id_transaccion=id_transaccion, hora=hora)


# Una compra de prueba con una tarjeta virtual: el banco la aprueba o la deniega
# y crea la transacción. Va como crear tarjeta virtual: todo se vuelve a comprobar aquí.
@app.route("/autorizar-transaccion", methods=["GET", "POST"])
def autorizar_transaccion():
    activas = tarjetas_virtuales_activas()
    if activas is None:
        texto = "No se han podido cargar las tarjetas. Inténtalo más tarde."
        return render_template("resultado.html", titulo="Autorizar transacción", texto=texto)

    if request.method == "GET":
        return render_template("autorizar_transaccion.html", tarjetas=activas)

    if request.form.get("confirmo") != "si":
        texto = "No se ha hecho ninguna compra: falta marcar la casilla de confirmación."
        return render_template("resultado.html", titulo="Autorizar transacción", texto=texto)

    # Solo se acepta el id de una de nuestras tarjetas virtuales activas
    id_tarjeta = request.form.get("id_tarjeta")
    if id_tarjeta not in [t["id"] for t in activas]:
        texto = "No se ha hecho ninguna compra: esa tarjeta no se puede usar."
        return render_template("resultado.html", titulo="Autorizar transacción", texto=texto)

    error = "Datos no válidos: el importe va de 0,01 a 5000 €, el comercio tiene de 2 a 120 caracteres, el país son 2 letras (ES, FR…) y el tipo de comercio (MCC) son 4 cifras."
    try:
        importe = round(float(request.form.get("importe")), 2)
    except (TypeError, ValueError):
        return render_template("resultado.html", titulo="Autorizar transacción", texto=error)
    comercio = (request.form.get("comercio") or "").strip()
    pais = (request.form.get("pais") or "").strip().upper()
    mcc = (request.form.get("mcc") or "").strip()
    importe_ok = 0 < importe <= 5000
    comercio_ok = 2 <= len(comercio) <= 120 and comercio.isprintable()  # sin saltos de línea ni caracteres raros
    pais_ok = len(pais) == 2 and pais.isascii() and pais.isalpha()
    mcc_ok = len(mcc) == 4 and mcc.isascii() and mcc.isdigit()  # como pide la documentación: 4 cifras
    if not (importe_ok and comercio_ok and pais_ok and mcc_ok):
        return render_template("resultado.html", titulo="Autorizar transacción", texto=error)

    compra, motivo = mkd_api.autorizar_transaccion(id_tarjeta, importe, comercio, pais, mcc)
    if compra is None:
        texto = "No se ha hecho la compra. " + motivo
        return render_template("resultado.html", titulo="Autorizar transacción", texto=texto)

    # El banco puede contestar bien y aun así denegarla: se enseña el estado tal cual lo manda
    flash("El banco ha contestado: compra de " + str(compra["amount"]) + " € en " + compra["merchant_name"] + ", estado " + compra["status"] + ".")
    return redirect(url_for("listar_transacciones"))


# BLOQUE 8: LISTAR ALERTAS, CONSULTAR ALERTA Y CONFIRMAR ALERTA
@app.route("/listar-alertas")
def listar_alertas():
    lista = mkd_api.listar_alertas()
    hora = datetime.now().strftime("%d/%m/%Y a las %H:%M:%S")
    return render_template("listar_alertas.html", alertas=lista, hora=hora)


# Una sola alerta, con todos sus datos. El id se comprueba igual que el de una tarjeta.
@app.route("/consultar-alerta/<uuid:id_alerta>")
def consultar_alerta(id_alerta):
    datos = mkd_api.consultar_alerta(str(id_alerta))
    if datos is None:
        texto = "No se ha podido cargar esa alerta: no existe, no es de tu grupo o el banco ha dado un error."
        return render_template("resultado.html", titulo="Consultar alerta", texto=texto), 404
    hora = datetime.now().strftime("%d/%m/%Y a las %H:%M:%S")
    return render_template("consultar_alerta.html", a=datos, id_alerta=id_alerta, hora=hora)


# Confirmar una alerta le dice al banco que la habéis revisado. Va igual que revocar.
@app.route("/confirmar-alerta", methods=["GET", "POST"])
def confirmar_alerta():
    lista = mkd_api.listar_alertas()
    if lista is None:
        texto = "No se han podido cargar las alertas. Inténtalo más tarde."
        return render_template("resultado.html", titulo="Confirmar alerta", texto=texto)

    if request.method == "GET":
        return render_template("confirmar_alerta.html", alertas=lista)

    if request.form.get("confirmo") != "si":
        texto = "No se ha confirmado nada: falta marcar la casilla de confirmación."
        return render_template("resultado.html", titulo="Confirmar alerta", texto=texto)

    # Solo se acepta el id de una de nuestras alertas, nunca uno inventado
    id_alerta = request.form.get("id_alerta")
    if id_alerta not in [a["id"] for a in lista]:
        texto = "No se ha confirmado nada: esa alerta no es de tu grupo."
        return render_template("resultado.html", titulo="Confirmar alerta", texto=texto)

    confirmada, motivo = mkd_api.confirmar_alerta(id_alerta)
    if confirmada is None:
        texto = "No se ha confirmado la alerta. " + motivo
        return render_template("resultado.html", titulo="Confirmar alerta", texto=texto)

    flash("Hecho: se ha confirmado la alerta «" + confirmada["title"] + "».")
    return redirect(url_for("listar_alertas"))


# BLOQUE 9: ERRORES
@app.errorhandler(CSRFError)
def formulario_no_valido(error):
    registrar("DENEGADO", "CSRF: " + error.description)
    texto = "No se ha hecho nada: el formulario ha caducado o no viene de esta página. Vuelve a abrirlo e inténtalo otra vez."
    return render_template("resultado.html", titulo="Formulario no válido", texto=texto), 400


@app.errorhandler(requests.RequestException)
def banco_no_responde(error):
    print("No se ha podido conectar con el banco:", type(error).__name__)
    return render_template("sin_conexion.html"), 503


# Cualquier otro fallo que no esperábamos (por ejemplo, que el banco conteste algo raro):
# se apunta en el registro y el usuario ve un mensaje de la app, nunca la traza
@app.errorhandler(500)
def error_inesperado(error):
    original = getattr(error, "original_exception", None)
    registrar("ERROR", type(original).__name__)
    texto = "Ha habido un error inesperado. Vuelve al inicio y mira en las listas cómo ha quedado todo antes de repetir nada."
    return render_template("resultado.html", titulo="Error inesperado", texto=texto), 500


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
        registrar("FALLO", "login no válido")
        texto = "No se ha podido iniciar sesión. Vuelve a intentarlo desde el inicio."
        return render_template("resultado.html", titulo="Iniciar sesión", texto=texto), 400

    # Al entrar se empieza una sesión limpia: no se aprovecha nada de la anterior
    session.clear()

    # El rol viene en el ID token, que ya está comprobado (firma, emisor, audiencia, caducidad).
    # Sin consulta ni gestion no se entra: se deniega por defecto
    roles = datos.get("roles")
    if not isinstance(roles, list):
        roles = []  # solo vale una lista: un texto como "gestion-falso" no cuenta como gestion
    if "gestion" in roles:
        rol = "gestion"
    elif "consulta" in roles:
        rol = "consulta"
    else:
        registrar("DENEGADO", "sin rol consulta ni gestion", usuario=datos.get("preferred_username"))
        texto = "Tu usuario no tiene permiso para usar esta app: le falta el rol consulta o gestion en Keycloak."
        # Keycloak sigue con la sesión abierta, así que "Volver al inicio" te volvería a meter con este
        # mismo usuario. Por eso aquí el enlace es para cerrar la sesión allí y poder entrar con otro
        salida = auth.direccion_de_salida(url_for("inicio", _external=True))
        return render_template("resultado.html", titulo="Sin permiso", texto=texto, salida=salida), 403

    session.permanent = True
    session["usuario"] = datos.get("preferred_username")
    session["nombre"] = datos.get("name") or datos.get("preferred_username")
    session["rol"] = rol
    session["entrada"] = time.time()  # para el tope de 1 hora
    registrar("ENTRA")
    respuesta = redirect(url_for("inicio"))
    # La cookie aviso dura hasta cerrar el navegador, y va a la misma ruta que la de sesión
    respuesta.set_cookie(AVISO, "1", secure=app.config["SESSION_COOKIE_SECURE"], httponly=True, samesite="Lax",
                         path=app.config["SESSION_COOKIE_PATH"])
    return respuesta


# Solo por POST y con código CSRF: así otra web no te puede cerrar la sesión
@app.route("/logout", methods=["POST"])
def logout():
    registrar("SALE")
    # Primero se cierra la sesión de la app: se borra todo lo de la cookie
    session.clear()
    # Y luego la de Keycloak, que nos devolverá a la página de inicio
    vuelta = url_for("inicio", _external=True)
    respuesta = auth.salir_de_keycloak(vuelta)
    if respuesta is None:
        texto = "Has cerrado la sesión en la app, pero no se ha podido conectar con Keycloak para cerrarla también allí. Cierra el navegador para terminar."
        respuesta = make_response(render_template("resultado.html", titulo="Cerrar sesión", texto=texto), 503)
    # La has cerrado tú, así que no hay que avisar de que ha caducado
    respuesta.delete_cookie(AVISO, path=app.config["SESSION_COOKIE_PATH"])
    return respuesta


# BLOQUE 11: ARRANCAR EN TU ORDENADOR (en el servidor la arranca gunicorn)
if __name__ == "__main__":
    app.config["SESSION_COOKIE_SECURE"] = False  # en tu ordenador no hay https
    app.config["SESSION_COOKIE_PATH"] = "/"  # y la app está en la raíz, no en /banco
    app.run()  # sin debug: un fallo nunca enseña la traza (técnico, apartado 5)