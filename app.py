import json

from flask import Flask, render_template

import mkd_api

app = Flask(__name__)


# La carta: la página de inicio
@app.route("/")
def inicio():
    return render_template("inicio.html")


# Al pulsar "Ver mis tarjetas": se las pedimos al banco
@app.route("/tarjetas")
def tarjetas():
    lista = mkd_api.pedir("/api/v1/cards")
    if lista is None:
        texto = "No se han podido cargar las tarjetas. Inténtalo más tarde."
    else:
        texto = json.dumps(lista, indent=2, ensure_ascii=False)
    return render_template("resultado.html", titulo="Mis tarjetas", texto=texto)


if __name__ == "__main__":
    app.run(debug=True)