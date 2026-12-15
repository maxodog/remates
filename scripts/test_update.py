#!/usr/bin/env python3
"""Pruebas del lector: interpretación de avisos, unión con el historial y paginación contra un sitio simulado."""
import json
import os
import sys
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update as u  # noqa: E402

TODAY = date(2026, 12, 15)
UF = 41550.02

AD1 = ("REMATE. 22° JUZGADO CIVIL DE SANTIAGO, Huérfanos 1409, piso 4. En causa Rol C-4617-2025, el 4 de enero de 2027, "
       "a las 12:00 horas, se subastará por videoconferencia Zoom el departamento 102 del edificio ubicado en Av. Providencia 1234, "
       "comuna de Providencia, inscrito a fojas 22585 N° 16011 del año 2016 el 13 de marzo de 2016 del Conservador de Bienes Raíces de Santiago. "
       "Mínimo de la subasta $ 165.146.672.- Garantía 10% vale vista.")
AD2 = ("REMATE: 3º Juzgado Civil de Santiago, el 6 de enero de 2027 a las 15:30 horas, en el tribunal, casa ubicada en calle Los Aromos 55, "
       "comuna de San Pedro de la Paz, Rol C-100-2024. El mínimo para las posturas será la suma de 3.175,440 Unidades de Fomento. Presencial.")
AD3 = ("Primer aviso. Juzgado de Letras de Melipilla, el 5 de enero a las 12:00 horas se rematará sitio 12 de Villa Alemana. "
       "Mínimo subasta $45.000.000. Rol 123-2025.")


def check(name, got, want):
    ok = got == want
    print(("OK   " if ok else "FALLA"), name, "" if ok else "-> %r (esperado %r)" % (got, want))
    return ok


def main():
    ok = True
    a1 = u.parse_ad(AD1, TODAY, UF)
    ok &= check("ad1 fecha", a1["fecha"], "2027-01-04")
    ok &= check("ad1 hora", a1["hora"], "12:00")
    ok &= check("ad1 minimo", (a1["minimo"], a1["unidad"], a1["minimo_clp"]), (165146672.0, "CLP", 165146672))
    ok &= check("ad1 tribunal", a1["tribunal"], "22º Juzgado Civil Santiago")
    ok &= check("ad1 comuna/region", (a1["comuna"], a1["region"], a1["region_orden"]), ("Providencia", "Metropolitana", 7))
    ok &= check("ad1 tipo/modalidad", (a1["tipo"], a1["modalidad"]), ("Departamento", "Online"))
    a2 = u.parse_ad(AD2, TODAY, UF)
    ok &= check("ad2 minimo UF", (a2["minimo"], a2["unidad"], a2["minimo_clp"]), (3175.44, "UF", round(3175.44 * UF)))
    ok &= check("ad2 comuna/region", (a2["comuna"], a2["region"]), ("San Pedro de la Paz", "Biobío"))
    ok &= check("ad2 tipo/modalidad", (a2["tipo"], a2["modalidad"]), ("Casa", "Presencial"))
    a3 = u.parse_ad(AD3, TODAY, UF)
    ok &= check("ad3 fecha sin año", a3["fecha"], "2027-01-05")
    ok &= check("ad3 comuna (no la del tribunal)", a3["comuna"], "Villa Alemana")
    ok &= check("ad3 tribunal", a3["tribunal"], "Juzgado de Letras Melipilla")
    ok &= check("ad3 tipo", a3["tipo"], "Sitio / terreno")

    # unión con historial
    curado = {"id": "m-00", "fuente": "clasificados.cl", "estado": "activo", "comuna": "Providencia", "region": "Metropolitana", "region_orden": 4,
              "tipo": "Oficina / local", "descripcion": "x", "fecha": "2027-01-04", "hora": "12:00", "modalidad": "Online", "minimo": 165146672.0,
              "unidad": "CLP", "minimo_clp": 165146672, "tribunal": "22º Juzgado Civil Santiago", "nota": None, "costas": None,
              "primera_vez": "2026-12-14", "ultima_vez": "2026-12-14", "faltas": 0, "precio_cierre": None, "revision": "manual"}
    viejo = dict(curado, id="m-01", fecha="2026-12-20", minimo=1.0, minimo_clp=1, tribunal="9º Juzgado Civil Santiago", hora="10:00")
    doc = {"rows": [curado, viejo]}
    nuevos, retirados, unicos = u.merge(doc, [u.parse_ad(t, TODAY, UF) for t in (AD1, AD1, AD2, AD3)], TODAY)
    ok &= check("merge: únicos", unicos, 3)
    ok &= check("merge: nuevos (el curado no se duplica)", nuevos, 2)
    ok &= check("merge: curado se mantiene manual", (doc["rows"][0]["revision"], doc["rows"][0]["ultima_vez"], doc["rows"][0]["primera_vez"]), ("manual", "2026-12-15", "2026-12-14"))
    ok &= check("merge: fila no vista suma una falta", doc["rows"][1]["faltas"], 1)
    for i in range(2):
        u.merge(doc, [u.parse_ad(t, TODAY, UF) for t in (AD1, AD2, AD3)], TODAY)
    ok &= check("merge: se retira tras 3 faltas", doc["rows"][1]["estado"], "retirado")
    later = date(2027, 1, 5)
    u.merge(doc, [u.parse_ad(AD3, later, UF)], later)
    ok &= check("merge: fecha pasada pasa a realizado", doc["rows"][0]["estado"], "realizado")

    # paginación contra un sitio simulado con el mismo esquema de ASP.NET
    pages = {1: [AD1, AD2], 2: [AD3], 3: ["Otro aviso. 1º Juzgado Civil de Santiago el 8 de enero de 2027 a las 10:00 horas casa en comuna de Maipú. Mínimo $30.000.000."]}

    def html(n):
        links = "".join('<a id="ContenidoSeccion_rPaginacion_hpagina_%d" href="javascript:__doPostBack(\'ctl00$ContenidoSeccion$rPaginacion$ctl%02d$hpagina\',\'\')">%d</a>' % (i - 1, i - 1, i) for i in pages)
        spans = "".join('<span id="ContenidoSeccion_rptAvisosOcla_lblTexto_%d">%s</span>' % (i, t) for i, t in enumerate(pages[n]))
        return ('<html><body><form method="post" action="clasificados.aspx"><input type="hidden" name="__VIEWSTATE" value="VS"/>'
                '<input type="hidden" name="__EVENTVALIDATION" value="EV"/><input type="hidden" name="__EVENTTARGET" value=""/>'
                '<input type="submit" name="btn" value="Buscar"/>%s%s</form></body></html>' % (links, spans))

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, body):
            b = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            self._send(html(1))

        def do_POST(self):
            q = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            tgt = q.get("__EVENTTARGET", [""])[0]
            good = q.get("__VIEWSTATE") == ["VS"] and "btn" not in q
            n = {"ctl00$ContenidoSeccion$rPaginacion$ctl%02d$hpagina" % (i - 1): i for i in pages}.get(tgt)
            self._send(html(n) if (good and n) else "<html><body>error</body></html>")

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    got = u.fetch_ads("http://127.0.0.1:%d/clasificados.aspx" % srv.server_port)
    srv.shutdown()
    ok &= check("paginación: 4 avisos de 3 páginas", sorted(got), sorted(pages[1] + pages[2] + pages[3]))

    print("\nTODO OK" if ok else "\nHAY FALLAS")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
