import requests

from datetime import datetime

from flask import Flask, redirect, render_template, request, url_for

from werkzeug.middleware.proxy_fix import ProxyFix

import mkd_api

app = Flask(__name__)

# En el servidor, Apache nos pasa las visitas y nos cuenta de dónde vienen:
# que estamos dentro de /banco, que el usuario entró por https y su IP de verdad
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)


# La carta: la página de inicio
@app.route("/")
def inicio():
    return render_template("inicio.html")


# Para que la tabla se entienda: los códigos del banco en español.
# Si llega un código que no está aquí, se enseña tal cual.
TIPOS = {"MAIN": "Principal", "VIRTUAL": "Virtual"}
ESTADOS = {"ACTIVE": "Activa", "REVOKED": "Revocada", "BLOCKED": "Bloqueada"}


# Al pulsar "Ver mis tarjetas": se las pedimos al banco y las enseñamos en una tabla
@app.route("/tarjetas")
def tarjetas():
    lista = mkd_api.pedir("/api/v1/cards")
    hora = datetime.now().strftime("%d/%m/%Y a las %H:%M:%S")
    return render_template("tarjetas.html", tarjetas=lista, hora=hora, tipos=TIPOS, estados=ESTADOS)


# Crear tarjeta virtual: con GET enseña el formulario, con POST la crea
@app.route("/crear-tarjeta", methods=["GET", "POST"])
def crear_tarjeta():
    if request.method == "GET":
        return render_template("crear_tarjeta.html")

    # Llegan los datos del formulario. Los volvemos a comprobar aquí,
    # porque lo que comprueba el navegador un atacante se lo puede saltar.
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
    # Normas del banco: como mucho 4000 € (el crédito de la cuenta),
    # y las de un solo uso caducan como mucho a los 90 días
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

    # Creada: mandamos al navegador a la lista. Así, si pulsas F5, no se crea otra.
    return redirect(url_for("tarjetas"))


# Las tarjetas que se pueden revocar: las virtuales que siguen activas
def tarjetas_revocables():
    lista = mkd_api.pedir("/api/v1/cards")
    if lista is None:
        return None
    revocables = []
    for t in lista:
        if t["type"] == "VIRTUAL" and t["status"] == "ACTIVE":
            revocables.append(t)
    return revocables


# Revocar tarjeta virtual: con GET enseña el formulario, con POST la revoca
@app.route("/revocar-tarjeta", methods=["GET", "POST"])
def revocar_tarjeta():
    revocables = tarjetas_revocables()
    if revocables is None:
        texto = "No se han podido cargar las tarjetas. Inténtalo más tarde."
        return render_template("resultado.html", titulo="Revocar tarjeta", texto=texto)

    if request.method == "GET":
        return render_template("revocar_tarjeta.html", tarjetas=revocables)

    # Llega el formulario: lo comprobamos todo en el servidor
    if request.form.get("confirmo") != "si":
        texto = "No se ha revocado nada: falta marcar la casilla de confirmación."
        return render_template("resultado.html", titulo="Revocar tarjeta", texto=texto)

    # El id va a ir dentro de la dirección del banco, así que solo aceptamos
    # el de una de nuestras tarjetas revocables, nunca uno inventado.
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

    # Revocada: a la lista, donde se verá con su estado nuevo
    return redirect(url_for("tarjetas"))


# Transacciones: se las pedimos al banco y las enseñamos en una tabla.
# El banco da 100 si no le decimos nada; le pedimos 500, que es su máximo.
@app.route("/transacciones")
def transacciones():
    lista = mkd_api.pedir("/api/v1/transactions?limit=500")
    hora = datetime.now().strftime("%d/%m/%Y a las %H:%M:%S")
    return render_template("transacciones.html", transacciones=lista, hora=hora)


# Alertas de seguridad: igual que las transacciones
@app.route("/alertas")
def alertas():
    lista = mkd_api.pedir("/api/v1/alerts?limit=500")
    hora = datetime.now().strftime("%d/%m/%Y a las %H:%M:%S")
    return render_template("alertas.html", alertas=lista, hora=hora)


# Si el banco no contesta (no hay red, está caído o tarda más de 10 segundos),
# requests da un error. Pase en la página que pase, en vez del error técnico
# enseñamos un aviso con un enlace para reintentar.
@app.errorhandler(requests.RequestException)
def banco_no_responde(error):
    print("No se ha podido conectar con el banco:", type(error).__name__)
    return render_template("sin_conexion.html"), 503


if __name__ == "__main__":
    app.run(debug=True)
