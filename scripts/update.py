#!/usr/bin/env python3
"""Actualiza data/remates.json con los avisos de remates de propiedades de clasificados.cl.

Lee las páginas del listado (ASP.NET con paginación por postback), extrae los campos de cada
aviso con reglas de texto y los une al historial: un remate que ya estaba solo actualiza su
"última vez visto"; uno nuevo se agrega; uno que deja de aparecer pasa a "retirado" tras 3
ejecuciones seguidas sin verlo, y uno cuya fecha ya pasó pasa a "realizado".

Los datos que lee este script son automáticos y pueden tener errores: las filas nuevas se marcan
con revision="automática". El precio de cierre no existe en la fuente (campo precio_cierre queda nulo).
"""
import hashlib
import json
import os
import re
import sys
import unicodedata
from datetime import date, datetime
from zoneinfo import ZoneInfo

URL = "https://www.clasificados.cl/clasificados.aspx?categoria=clasificacion&clasificacion=1616"
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "remates.json")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
MIN_AVISOS = 20      # por debajo de esto se considera que la lectura falló y no se toca el historial
FALTAS_PARA_RETIRAR = 3

REGIONES = [
    ("Arica y Parinacota", 1), ("Tarapacá", 2), ("Antofagasta", 3), ("Atacama", 4), ("Coquimbo", 5),
    ("Valparaíso", 6), ("Metropolitana", 7), ("O'Higgins", 8), ("Maule", 9), ("Ñuble", 10),
    ("Biobío", 11), ("La Araucanía", 12), ("Los Ríos", 13), ("Los Lagos", 14), ("Aysén", 15), ("Magallanes", 16),
]
REGION_ORDEN = dict(REGIONES)

COMUNAS = {
    "Metropolitana": "Santiago,Cerrillos,Cerro Navia,Conchalí,El Bosque,Estación Central,Huechuraba,Independencia,La Cisterna,La Florida,La Granja,La Pintana,La Reina,Las Condes,Lo Barnechea,Lo Espejo,Lo Prado,Macul,Maipú,Ñuñoa,Pedro Aguirre Cerda,Peñalolén,Providencia,Pudahuel,Quilicura,Quinta Normal,Recoleta,Renca,San Joaquín,San Miguel,San Ramón,Vitacura,Puente Alto,Pirque,San José de Maipo,Colina,Lampa,Til Til,San Bernardo,Buin,Calera de Tango,Paine,Melipilla,Alhué,Curacaví,María Pinto,San Pedro,Talagante,El Monte,Isla de Maipo,Padre Hurtado,Peñaflor",
    "Arica y Parinacota": "Arica,Putre,Camarones",
    "Tarapacá": "Iquique,Alto Hospicio,Pozo Almonte",
    "Antofagasta": "Antofagasta,Calama,Mejillones,Tocopilla,Taltal,San Pedro de Atacama",
    "Atacama": "Copiapó,Caldera,Vallenar,Chañaral,Tierra Amarilla,Huasco",
    "Coquimbo": "La Serena,Coquimbo,Ovalle,Illapel,Vicuña,Los Vilos,Salamanca,Andacollo,Monte Patria",
    "Valparaíso": "Valparaíso,Viña del Mar,Concón,Quilpué,Villa Alemana,Quillota,La Calera,Limache,Olmué,San Antonio,Cartagena,El Quisco,El Tabo,Algarrobo,Casablanca,San Felipe,Los Andes,Quintero,Puchuncaví,La Ligua,Zapallar,Papudo,Santo Domingo,Calle Larga,Hijuelas,Nogales",
    "O'Higgins": "Rancagua,Machalí,San Fernando,Rengo,Graneros,Santa Cruz,San Vicente,Pichilemu,Requínoa,Mostazal,Codegua,Doñihue,Coltauco,Peumo,Chimbarongo,Nancagua",
    "Maule": "Talca,Curicó,Linares,Cauquenes,Sagrada Familia,Constitución,Molina,Parral,San Clemente,Maule,Teno,Romeral,Longaví,San Javier,Villa Alegre",
    "Ñuble": "Chillán,Chillán Viejo,San Carlos,Bulnes,Quillón,Coihueco,Yungay",
    "Biobío": "Concepción,Talcahuano,San Pedro de la Paz,Chiguayante,Hualpén,Coronel,Lota,Los Ángeles,Penco,Tomé,Hualqui,Lebu,Arauco,Cañete,Mulchén,Nacimiento,Laja,Santa Juana",
    "La Araucanía": "Temuco,Padre Las Casas,Villarrica,Pucón,Angol,Lautaro,Victoria,Nueva Imperial,Carahue,Freire,Gorbea,Loncoche,Curacautín,Traiguén",
    "Los Ríos": "Valdivia,La Unión,Panguipulli,Río Bueno,Lanco,Paillaco,Los Lagos,Mariquina,Futrono",
    "Los Lagos": "Puerto Montt,Puerto Varas,Osorno,Castro,Ancud,Calbuco,Frutillar,Llanquihue,Quellón,Purranque,Dalcahue,Chonchi,Fresia",
    "Aysén": "Coyhaique,Puerto Aysén,Chile Chico",
    "Magallanes": "Punta Arenas,Puerto Natales,Porvenir,Cabo de Hornos",
}


def norm(s):
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).strip().lower()


COMUNA_REGION = {}
for _reg, _lst in COMUNAS.items():
    for _c in _lst.split(","):
        COMUNA_REGION.setdefault(norm(_c), (_c, _reg))

MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
         "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}


# ---------------------------------------------------------------- lectura del sitio
def fetch_ads(url=URL, max_pages=30):
    import requests
    from bs4 import BeautifulSoup

    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "es-CL,es;q=0.9"})

    def soup_of(resp):
        resp.raise_for_status()
        return BeautifulSoup(resp.text, "html.parser")

    def form_data(soup):
        form = soup.find("form")
        data = {}
        for inp in form.find_all(["input", "select", "textarea"]):
            name = inp.get("name")
            if not name:
                continue
            typ = (inp.get("type") or "").lower()
            if typ in ("submit", "button", "image", "file", "reset"):
                continue
            if typ in ("checkbox", "radio") and not inp.has_attr("checked"):
                continue
            if inp.name == "select":
                opt = inp.find("option", selected=True) or inp.find("option")
                data[name] = opt.get("value", "") if opt else ""
            else:
                data[name] = inp.get("value", "")
        return data, form.get("action") or url

    def ads_of(soup):
        out = []
        for sp in soup.select('span[id^="ContenidoSeccion_rptAvisosOcla_lblTexto_"]'):
            t = re.sub(r"\s+", " ", sp.get_text(" ")).strip()
            if t:
                out.append(t)
        return out

    def page_links(soup):
        # <a id="ContenidoSeccion_rPaginacion_hpagina_1" href="javascript:__doPostBack('ctl00$...$ctl01$hpagina','')">2</a>
        res = {}
        for a in soup.find_all("a", href=True):
            m = re.search(r"__doPostBack\('([^']*[Pp]aginacion[^']*)'", a["href"])
            txt = a.get_text(strip=True)
            if m and txt.isdigit():
                res[int(txt)] = m.group(1)
        return res

    first = soup_of(s.get(url, timeout=60))
    base, action = form_data(first)
    post_url = requests.compat.urljoin(url, action)
    ads = ads_of(first)
    m = re.search(r"\((\d+)\)", first.title.get_text() if first.title else "")
    fetch_ads.declarado = int(m.group(1)) if m else None   # "Remates de propiedades (89)"
    visited = {1}
    links = page_links(first)
    queue = sorted(p for p in links if p not in visited)
    while queue and len(visited) < max_pages:
        p = queue.pop(0)
        if p in visited:
            continue
        visited.add(p)
        payload = dict(base)
        payload["__EVENTTARGET"] = links[p]
        payload["__EVENTARGUMENT"] = ""
        page = soup_of(s.post(post_url, data=payload, timeout=60, headers={"Referer": url}))
        ads += ads_of(page)
        for q, tgt in page_links(page).items():
            links.setdefault(q, tgt)
            if q not in visited and q not in queue:
                queue.append(q)
        queue.sort()
    return ads


# ---------------------------------------------------------------- interpretación de cada aviso
def chile_number(txt):
    t = txt.strip().strip(".-")
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    else:
        t = t.replace(".", "")
    return float(t)


def parse_date(text, today):
    """Primera fecha del texto que sea de hoy en adelante (así se saltan fechas de inscripciones y resoluciones)."""
    rx = re.compile(r"(\d{1,2})\s+(?:de\s+)?(" + "|".join(MESES) + r")(?:\s+(?:de|del)\s+|\s+)?(\d{4})?", re.I)
    for m in rx.finditer(text):
        d, mes, y = int(m.group(1)), MESES[m.group(2).lower()], m.group(3)
        try:
            cand = date(int(y), mes, d) if y else date(today.year, mes, d)
            if not y and cand < today:
                cand = date(today.year + 1, mes, d)
        except ValueError:
            continue
        if cand >= today:
            return cand.isoformat()
    return None


def parse_hour(text):
    m = re.search(r"a\s+las?\s+(\d{1,2})[:\.](\d{2})", text, re.I) or re.search(r"(\d{1,2})[:\.](\d{2})\s*(?:hrs?|horas|h\b)", text, re.I)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    return "%02d:%02d" % (h, mi) if h < 24 and mi < 60 else None


def parse_minimo(text):
    m = re.search(r"m[ií]nimo[^$\d]{0,160}?(?:\$\s?([\d\.]+)|([\d\.]+(?:,\d+)?)\s*(?:U\.?F\.?|Unidades\s+de\s+Fomento)|(?:U\.?F\.?)\s*([\d\.]+(?:,\d+)?))", text, re.I)
    if not m:
        return None, None
    try:
        if m.group(1):
            return float(m.group(1).strip(".").replace(".", "")), "CLP"
        return chile_number(m.group(2) or m.group(3)), "UF"
    except ValueError:
        return None, None


def parse_tribunal(text):
    city = r"([A-ZÁÉÍÓÚÑ]{2,}(?:\s+[A-ZÁÉÍÓÚÑ]{2,})?|[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+)?)"
    m = re.search(r"(\d{1,2})\s*[º°o]?\s*\.?\s*(?i:juzgado)\s+(?i:(civil|de\s+letras))\s*(?:(?i:de)\s+)?" + city, text)
    if m:
        kind = "Civil" if m.group(2).lower().startswith("civil") else "de Letras"
        c = m.group(3).strip()
        c = c.title() if c.isupper() else c
        return "%dº Juzgado %s %s" % (int(m.group(1)), kind, c)
    m = re.search(r"(?i:juzgado\s+de\s+letras)\s+(?:(?i:de)\s+)?" + city, text)
    if m:
        c = m.group(1).strip()
        return "Juzgado de Letras " + (c.title() if c.isupper() else c)
    m = re.search(r"(juez\s+(?:árbitro|arbitro|partidor|partidora)[^,.;]{0,60})", text, re.I)
    if m:
        return m.group(1).strip().capitalize()
    return None


def parse_comuna(text):
    m = re.search(r"comuna\s+(?:y\s+ciudad\s+)?de\s+([A-ZÁÉÍÓÚÑ][\wáéíóúñ]*(?:\s+(?:(?:de|del|la|las|los|y)\s+)*[A-ZÁÉÍÓÚÑ][\wáéíóúñ]*){0,3})", text)
    if m:
        parts = m.group(1).split()
        for n in range(len(parts), 0, -1):          # recorta hasta calzar con una comuna conocida
            k = norm(" ".join(parts[:n]))
            if k in COMUNA_REGION:
                return COMUNA_REGION[k][0]
        return " ".join(parts[:2])
    # sin "comuna de": primera comuna conocida mencionada, sin contar la ciudad del tribunal ni de la notaría
    low = norm(re.sub(r"(?i)(juzgado|notar[ií]a|conservador)[^,.;]{0,60}", " ", text))
    best = None
    for k, (name, _reg) in COMUNA_REGION.items():
        m2 = re.search(r"\b" + re.escape(k) + r"\b", low)
        if m2 and (best is None or m2.start() < best[0] or (m2.start() == best[0] and len(k) > len(best[2]))):
            best = (m2.start(), name, k)
    return best[1] if best else None


def parse_tipo(text):
    low = norm(text)
    groups = [("Departamento", r"\b(departamento|depto|dpto)\b"), ("Oficina / local", r"\b(oficina|local comercial|bodega|taller|galpon)\b"),
              ("Parcela / lote rural", r"\b(parcela|hijuela|fundo|predio rustico|lote rural)\b"), ("Sitio / terreno", r"\b(sitio|terreno|lote)\b"),
              ("Casa", r"\b(casa|vivienda)\b")]
    best = None
    for name, rx in groups:
        m = re.search(rx, low)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), name)
    return best[1] if best else "Otro"


def parse_modalidad(text):
    low = norm(text)
    if re.search(r"zoom|videoconferencia|via remota|telematic|plataforma digital|en linea", low):
        return "Online"
    if re.search(r"presencial|concurrir|en la sala|en el tribunal|notaria", low):
        return "Presencial"
    return "Ver aviso"


def parse_descripcion(text):
    m = re.search(r"\b(departamento|depto|casa|sitio|parcela|lote|oficina|local|bodega|estacionamiento|propiedad|inmueble)\b[^.;]{0,110}", text, re.I)
    d = m.group(0) if m else text[:120]
    d = re.sub(r"\s+", " ", d).strip(" ,.-")
    return d[:140]


def parse_rol(text):
    m = re.search(r"rol\s*(?:n[°º\.]*\s*)?([A-Z]?-?\s?\d{1,6}\s?-\s?\d{4})", text, re.I)
    return re.sub(r"\s+", "", m.group(1)).upper() if m else None


def trib_key(t):
    if not t:
        return ""
    n = norm(t)
    num = re.match(r"(\d+)", n)
    last = n.split()[-1]
    return (num.group(1) if num else "") + "|" + last


def parse_ad(text, today, uf):
    fecha = parse_date(text, today)
    hora = parse_hour(text)
    minimo, unidad = parse_minimo(text)
    tribunal = parse_tribunal(text)
    comuna = parse_comuna(text)
    region = COMUNA_REGION.get(norm(comuna or ""), (None, "Sin clasificar"))[1] if comuna else "Sin clasificar"
    clp = None
    if minimo is not None:
        clp = round(minimo * uf) if unidad == "UF" else round(minimo)
    rol = parse_rol(text)
    key = "|".join([rol or "", trib_key(tribunal), fecha or "", hora or ""])
    if rol or fecha:
        rid = "a-" + hashlib.sha1(key.encode()).hexdigest()[:10]
    else:
        rid = "a-" + hashlib.sha1(norm(text)[:400].encode()).hexdigest()[:10]
    return {
        "id": rid, "comuna": comuna or "Sin dato", "region": region, "region_orden": REGION_ORDEN.get(region, 99),
        "tipo": parse_tipo(text), "descripcion": parse_descripcion(text), "fecha": fecha, "hora": hora,
        "modalidad": parse_modalidad(text), "minimo": minimo, "unidad": unidad, "minimo_clp": clp,
        "tribunal": tribunal, "nota": ("Rol " + rol) if rol else None, "costas": None,
        "texto": text[:3000],
    }


# ---------------------------------------------------------------- historial
def same(a, b):
    if a["id"] == b["id"]:
        return True
    if not a.get("fecha") or a.get("fecha") != b.get("fecha"):
        return False
    if a.get("minimo") is not None and a.get("unidad") == b.get("unidad") and b.get("minimo") is not None \
            and abs(a["minimo"] - b["minimo"]) <= max(1.0, 0.005 * a["minimo"]):
        return True
    if a.get("hora") and a.get("hora") == b.get("hora") and trib_key(a.get("tribunal")) and trib_key(a.get("tribunal")) == trib_key(b.get("tribunal")) \
            and a.get("comuna") == b.get("comuna"):
        return True
    return False


def merge(doc, scraped, today):
    rows = doc["rows"]
    iso = today.isoformat()
    uniq = []
    for s in scraped:
        if not any(same(u, s) for u in uniq):
            uniq.append(s)
    seen = set()
    nuevos = 0
    for s in uniq:
        e = next((r for r in rows if same(r, s)), None)
        if e is None:
            s.update(fuente="clasificados.cl", estado="activo", primera_vez=iso, ultima_vez=iso, faltas=0,
                     precio_cierre=None, revision="automática")
            rows.append(s)
            seen.add(s["id"])
            nuevos += 1
        else:
            e["ultima_vez"] = iso
            e["faltas"] = 0
            seen.add(e["id"])
            if e.get("estado") == "retirado":
                e["estado"] = "activo"
    retirados = 0
    for e in rows:
        e["region_orden"] = REGION_ORDEN.get(e.get("region"), 99)
        if e["id"] not in seen:
            e["faltas"] = e.get("faltas", 0) + 1
        if e.get("fecha") and e["fecha"] < iso:
            e["estado"] = "realizado"
        elif e["id"] not in seen and e.get("faltas", 0) >= FALTAS_PARA_RETIRAR and e.get("estado") == "activo":
            e["estado"] = "retirado"
            retirados += 1
    doc["actualizado"] = iso
    return nuevos, retirados, len(uniq)


def get_uf(today, fallback):
    try:
        import requests
        r = requests.get("https://mindicador.cl/api/uf/" + today.strftime("%d-%m-%Y"), timeout=30)
        v = r.json()["serie"][0]["valor"]
        return float(v), today.isoformat()
    except Exception:
        return fallback


def main():
    today = datetime.now(ZoneInfo("America/Santiago")).date()
    with open(DATA, encoding="utf-8") as f:
        doc = json.load(f)
    uf, uf_fecha = get_uf(today, (doc.get("uf", 40000.0), doc.get("uf_fecha")))
    ads = fetch_ads()
    with open(os.path.join(os.path.dirname(DATA), "crudos.json"), "w", encoding="utf-8") as f:
        json.dump({"leido": str(today), "avisos": ads}, f, ensure_ascii=False, indent=0)   # textos tal como vienen
    declarado = getattr(fetch_ads, "declarado", None)
    print("Avisos leídos:", len(ads), "· declarados por la página:", declarado)
    if declarado and len(ads) < 0.9 * declarado:
        print("ERROR: se leyeron menos avisos de los que declara la página; no se modifica el historial.", file=sys.stderr)
        return 2
    if "--solo-crudos" in sys.argv:
        print("Modo --solo-crudos: se guardan los textos y no se toca el historial.")
        return 0
    if len(ads) < MIN_AVISOS:
        print("ERROR: muy pocos avisos; no se modifica el historial.", file=sys.stderr)
        return 2
    scraped = [parse_ad(t, today, uf) for t in ads]
    nuevos, retirados, unicos = merge(doc, scraped, today)
    doc["uf"], doc["uf_fecha"] = uf, uf_fecha
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    msg = "Avisos únicos: %d · nuevos: %d · dejaron de aparecer: %d · total en historial: %d" % (unicos, nuevos, retirados, len(doc["rows"]))
    print(msg)
    summ = os.environ.get("GITHUB_STEP_SUMMARY")
    if summ:
        with open(summ, "a", encoding="utf-8") as f:
            f.write(msg + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
