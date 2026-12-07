"""Limpieza de HTML con formato (comentarios del diario).

Lista blanca estricta construida sobre html.parser: solo se conservan etiquetas de
formato básico; cualquier otra etiqueta se elimina (se conserva su texto, salvo en
script/style, que se descartan enteros) y todos los atributos se quitan salvo href en
enlaces http(s)/mailto. El resultado se puede mostrar con |safe.
"""
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlparse

PERMITIDAS = {"p", "br", "b", "strong", "i", "em", "u", "s", "ul", "ol", "li", "h3", "h4", "blockquote", "a"}
VACIAS = {"br"}
DESCARTAR_CONTENIDO = {"script", "style", "iframe", "object", "embed", "template", "noscript", "svg", "math"}
EQUIVALENTES = {"div": "p", "h1": "h3", "h2": "h3", "h5": "h4", "h6": "h4", "strike": "s", "del": "s"}


class _Limpiador(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.salida = []
        self.abiertas = []
        self.descartando = 0

    def handle_starttag(self, tag, attrs):
        tag = EQUIVALENTES.get(tag, tag)
        if tag in DESCARTAR_CONTENIDO:
            self.descartando += 1
            return
        if self.descartando or tag not in PERMITIDAS:
            return
        if tag in VACIAS:
            self.salida.append(f"<{tag}>")
            return
        if tag == "a":
            href = dict(attrs).get("href") or ""
            esquema = urlparse(href.strip()).scheme.lower()
            if esquema not in ("http", "https", "mailto"):
                return
            self.salida.append(f'<a href="{escape(href.strip(), quote=True)}" rel="noopener noreferrer nofollow" '
                               f'target="_blank">')
        else:
            self.salida.append(f"<{tag}>")
        self.abiertas.append(tag)

    def handle_startendtag(self, tag, attrs):
        if tag in VACIAS and not self.descartando:
            self.salida.append(f"<{tag}>")

    def handle_endtag(self, tag):
        tag = EQUIVALENTES.get(tag, tag)
        if tag in DESCARTAR_CONTENIDO:
            self.descartando = max(0, self.descartando - 1)
            return
        if self.descartando or tag not in self.abiertas:
            return
        while self.abiertas:
            abierta = self.abiertas.pop()
            self.salida.append(f"</{abierta}>")
            if abierta == tag:
                break

    def handle_data(self, data):
        if not self.descartando:
            self.salida.append(escape(data, quote=False))

    def resultado(self):
        while self.abiertas:
            self.salida.append(f"</{self.abiertas.pop()}>")
        return "".join(self.salida).strip()


def limpiar(html, max_len=20000):
    if not html:
        return ""
    p = _Limpiador()
    p.feed(str(html)[: max_len * 2])
    p.close()
    texto = p.resultado()
    return "" if texto in ("<p></p>", "<br>", "<p><br></p>") else texto[:max_len]
