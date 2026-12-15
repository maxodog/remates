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
REGION_ALIAS = {n.lower(): n for n, _ in REGIONES}
REGION_ALIAS["región metropolitana"] = "Metropolitana"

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
    "Los Lagos": "Puerto Montt,Los Muermos,Puerto Varas,Osorno,Castro,Ancud,Calbuco,Frutillar,Llanquihue,Quellón,Purranque,Dalcahue,Chonchi,Fresia",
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
    paginas = [1] * len(ads)
    fetch_ads.paginas = paginas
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
        nuevos_ads = ads_of(page)
        ads += nuevos_ads
        paginas += [p] * len(nuevos_ads)
        for q, tgt in page_links(page).items():
            links.setdefault(q, tgt)
            if q not in visited and q not in queue:
                queue.append(q)
        queue.sort()
    return ads



# ---------------------------------------------------------------- DICREP (Dirección General del Crédito Prendario)
DICREP_URL = "https://www.dicrep.gob.cl/remates-ley-20-000/"


def _dm(txt):
    return float(txt.strip(".").replace(".", ""))


def parse_dicrep(titulo, texto, enlace, today):
    """Una publicación de DICREP -> lista de filas (una por lote). El resultado sale de la etiqueta del título."""
    t = re.sub(r"\s+", " ", texto)
    tag = re.search(r"\[([A-ZÁÉÍÓÚ ]+)\]", titulo or "")
    resultado = {"ADJUDICADO": "Adjudicado", "SIN POSTOR": "Sin postor"}.get((tag.group(1).strip() if tag else ""))
    i = t.lower().find("subasta")
    t = t[i:] if i >= 0 else t
    m = re.search(r"Plazo\s+para\s+ofertar:?\s*Hasta\s+las\s+[\d:\.]+\s+horas\s+del\s+(\d{1,2})/(\d{1,2})/(\d{4})", t, re.I)
    fecha = None
    if m:
        fecha = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    else:
        f = [c for _, c in _fechas(t, today)]
        fecha = f[0] if f else None
    mh = re.search(r"desde\s+las\s+(\d{1,2})[:\.](\d{2})", t, re.I)
    hora = "%02d:%02d" % (int(mh.group(1)), int(mh.group(2))) if mh else None
    mt = re.search(r"Tribunal:\s*(.+?)\s+(?:Causa|Nombre del Martillero)", t)
    tribunal = ("DICREP · " + mt.group(1).strip()) if mt else "DICREP (bienes decomisados)"
    lotes = []
    multi = re.findall(r"(?:^|\s)(\d+)\.\s+((?:Lote|Departamento|Casa|Sitio|Parcela|Terreno)[^·]*?)·?\s*Postura\s+M[ií]nima:?\s*\$\s*\$?\s*([\d\.]+)", t, re.I)
    if multi:
        for _n, desc, mn in multi:
            lotes.append((desc.strip(" ,."), _dm(mn)))
    else:
        md = re.search(r"Direcci[oó]n\s*\d?\s*:\s*(.+?)\s*Postura\s+m[ií]nima", t, re.I)
        mm = re.search(r"Postura\s+m[ií]nima:?\s*\$\s*\$?\s*([\d\.]+)", t, re.I)
        lotes.append((md.group(1).strip(" ,.") if md else (titulo or ""), _dm(mm.group(1)) if mm else None))
    out = []
    for k, (desc, minimo) in enumerate(lotes):
        comuna = parse_comuna("se rematará " + desc) or "Sin dato"
        reg = COMUNA_REGION.get(norm(comuna), (comuna, None))[1]
        mr = re.search(r"regi[oó]n\s+(?:de\s+|del\s+)?([A-Za-zÁÉÍÓÚáéíóúñ' ]+?)(?:\.|,|$)", desc)
        if mr and mr.group(1).strip().lower() in REGION_ALIAS:
            reg = REGION_ALIAS[mr.group(1).strip().lower()]
        iso = fecha.isoformat() if fecha else None
        estado = "realizado" if (resultado or (fecha and fecha < today)) else "activo"
        out.append({
            "id": "d-" + hashlib.sha1((enlace + "#" + str(k)).encode()).hexdigest()[:10],
            "fuente": "dicrep.gob.cl", "estado": estado, "comuna": comuna, "region": reg or "Sin dato",
            "region_orden": REGION_ORDEN.get(reg, 99), "tipo": parse_tipo(desc), "descripcion": re.sub(r"\s+", " ", desc)[:140],
            "fecha": iso, "hora": hora, "modalidad": "Sobre cerrado", "minimo": minimo, "unidad": "CLP" if minimo else None,
            "minimo_clp": int(minimo) if minimo else None, "tribunal": tribunal,
            "nota": "Ofertas en sobre cerrado hasta las 13:00 del día; comisión 10% + IVA", "costas": None,
            "resultado": resultado, "precio_cierre": None, "enlace": enlace, "revision": "automática",
        })
    return out


def fetch_dicrep(today, url=DICREP_URL, max_pages=5):
    import requests
    from bs4 import BeautifulSoup
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "es-CL,es;q=0.9"})
    links, page = [], url
    for _ in range(max_pages):
        r = s.get(page, timeout=60)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        for a in soup.select("article a[href]"):
            if re.search(r"leer\s+m[aá]s", a.get_text(" "), re.I) and a["href"] not in links:
                links.append(a["href"])
        nxt = soup.select_one("a.next, a[rel=next]")
        if not nxt:
            break
        page = nxt["href"]
    rows = []
    for u in links:
        r = s.get(u, timeout=60)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        for x in soup(["script", "style", "nav", "header", "footer"]):
            x.decompose()
        h = soup.find(["h1", "h2"])
        rows += parse_dicrep(h.get_text(" ", strip=True) if h else "", soup.get_text(" "), u, today)
    return rows


def merge_dicrep(doc, nuevas, today, otras):
    """Agrega o actualiza filas de DICREP. 'otras' = filas de otras fuentes: si el remate ya está allí, no se duplica."""
    iso = today.isoformat()
    por_id = {r["id"]: r for r in doc["rows"]}
    nuevos = 0
    for n in nuevas:
        e = por_id.get(n["id"])
        if e is None:
            if any(same(r, n) for r in otras):
                continue
            n.update(primera_vez=iso, ultima_vez=iso, faltas=0)
            doc["rows"].append(n)
            nuevos += 1
        else:
            for k in ("estado", "resultado", "fecha", "hora", "minimo", "minimo_clp", "descripcion", "tribunal"):
                e[k] = n[k]
            e["ultima_vez"] = iso
    return nuevos


# ---------------------------------------------------------------- interpretación de cada aviso
def chile_number(txt):
    t = txt.strip().strip(".-")
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    else:
        t = t.replace(".", "")
    return float(t)


def _fechas(text, today):
    """Todas las fechas del texto, en orden de aparición: (posición, date)."""
    out = []
    rx = re.compile(r"(\d{1,2})\s+(?:de\s+)?(" + "|".join(MESES) + r")(?:\s+(?:de|del)\s+|\s+)?(\d{4})?", re.I)
    for m in rx.finditer(text):
        d, mes, y = int(m.group(1)), MESES[m.group(2).lower()], m.group(3)
        try:
            cand = date(int(y), mes, d) if y else date(today.year, mes, d)
            if not y and cand < today:
                cand = date(today.year + 1, mes, d)
        except ValueError:
            continue
        out.append((m.start(), cand))
    for m in re.finditer(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", text):
        try:
            out.append((m.start(), date(int(m.group(3)), int(m.group(2)), int(m.group(1)))))
        except ValueError:
            continue
    return sorted(out)


def parse_date(text, today):
    """Primera fecha del texto que sea de hoy en adelante (así se saltan fechas de inscripciones y resoluciones)."""
    for _, cand in _fechas(text, today):
        if cand >= today:
            return cand.isoformat()
    return None


def solo_fechas_pasadas(text, today):
    f = _fechas(text, today)
    return bool(f) and all(c < today for _, c in f)


def parse_hour(text):
    m = re.search(r"a\s+las?\s+(\d{1,2})[:\.](\d{2})", text, re.I) or re.search(r"(\d{1,2})[:\.](\d{2})\s*(?:hrs?|horas|h\b)", text, re.I)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    return "%02d:%02d" % (h, mi) if h < 24 and mi < 60 else None


def parse_minimo(text):
    uf = r"(?:U\.?F\.?\b|unidades\s+(?:de\s+)?fomento)"
    m = re.search(r"m[ií]nim[oa]s?[^$\d]{0,160}?(?:\$\s?([\d\.]+)|([\d\.]+(?:,\d+)?)[\s\.\-]*" + uf + r"|" + uf + r"\s*([\d\.]+(?:,\d+)?))", text, re.I)
    if not m:
        return None, None
    try:
        if m.group(1):
            return float(m.group(1).strip(".").replace(".", "")), "CLP"
        return chile_number(m.group(2) or m.group(3)), "UF"
    except ValueError:
        return None, None


def _ciudad_tribunal(txt):
    """Primera ciudad conocida (1 o 2 palabras) al inicio de txt; si no, la primera palabra."""
    w = re.findall(r"[a-záéíóúñü]+", txt.lower())[:3]
    while w and w[0] in ("de", "del", "la"):
        w = w[1:]
    for n in (2, 1):
        if len(w) >= n and norm(" ".join(w[:n])) in COMUNA_REGION:
            return " ".join(w[:n]).title()
    return w[0].title() if w else ""


_ORD = {"primer": 1, "primero": 1, "segundo": 2, "tercer": 3, "tercero": 3, "cuarto": 4, "quinto": 5, "sexto": 6, "septimo": 7,
        "octavo": 8, "noveno": 9, "decimo": 10, "undecimo": 11, "duodecimo": 12, "vigesimo": 20, "trigesimo": 30}


def _ordinal(words):
    """'decimo noveno' -> 19, 'vigesimo segundo' -> 22, 'octavo' -> 8."""
    tot = 0
    for w in words:
        w = norm(w)
        if w not in _ORD:
            return None
        v = _ORD[w]
        tot += v
    return tot or None


def parse_tribunal(text):
    m = re.search(r"(\d{1,2})\s*[º°o]?\s*\.?\s*juzgado\s+(civil|de\s+letras)\b([^,.;]{0,40})", text, re.I)
    num = kind = rest = None
    if m:
        num, kind, rest = int(m.group(1)), m.group(2), m.group(3)
    else:
        m = re.search(r"((?:[a-záéíóúñ]+\s+){1,2})juzgado\s+(civil|de\s+letras)\b([^,.;]{0,40})", text, re.I)
        if m:
            words = m.group(1).split()
            num = _ordinal(words) or (_ordinal(words[-1:]) if words else None)
            kind, rest = m.group(2), m.group(3)
    if num and kind:
        c = _ciudad_tribunal(rest)
        if c:
            return "%dº Juzgado %s %s" % (num, "Civil" if kind.lower().startswith("civil") else "de Letras", c)
    m = re.search(r"juzgado\s+de\s+letras\b([^,.;]{0,40})", text, re.I)
    if m and _ciudad_tribunal(m.group(1)):
        return "Juzgado de Letras " + _ciudad_tribunal(m.group(1))
    m = re.search(r"(juez(?:a)?\s+(?:árbitro|arbitro|partidor|partidora)[^,.;]{0,60})", text, re.I)
    if m:
        return m.group(1).strip().capitalize()
    return None


def parse_comuna(text):
    m0 = re.search(r"\b(?:se\s+)?(?:rematar[aá]n?|subastar[aá]n?)\b", text, re.I)
    tail = text[m0.start():] if m0 else text          # el tramo anterior es el tribunal (su comuna no es la del inmueble)
    for src in (tail, text):
        # "comuna de lo prado", "comuna y ciudad de santiago", "comuna santiago" (mayúsculas o minúsculas)
        for m in re.finditer(r"comuna\s+(?:y\s+ciudad\s+)?(?:de\s+)?([a-záéíóúñü]+(?:\s+[a-záéíóúñü]+){0,4})", src, re.I):
            parts = m.group(1).split()
            for n in range(len(parts), 0, -1):          # recorta hasta calzar con una comuna conocida
                k = norm(" ".join(parts[:n]))
                if k in COMUNA_REGION:
                    return COMUNA_REGION[k][0]
        if src is tail and m0:
            # sin "comuna de": comuna conocida entre comas o al final de la dirección, dentro del tramo del inmueble
            low = norm(re.sub(r"(?i)(juzgado|notar[ií]a|conservador)[^,.;]{0,60}", " ", src))
            best = None
            for k, (name, _reg) in COMUNA_REGION.items():
                m2 = re.search(r"(?:,|\ben\b|\bde\b)\s*" + re.escape(k) + r"\s*(?:,|\.|\bregion\b)", low)
                if m2 and (best is None or m2.start() < best[0]):
                    best = (m2.start(), name)
            if best:
                return best[1]
    return None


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
    if (not a.get("fecha") or not b.get("fecha")) and a.get("comuna") and a.get("comuna") == b.get("comuna") \
            and a.get("minimo") is not None and b.get("minimo") is not None and a.get("unidad") == b.get("unidad") \
            and abs(a["minimo"] - b["minimo"]) <= (0.5 if a.get("unidad") == "CLP" else 0.01):
        return True
    if not a.get("fecha") or a.get("fecha") != b.get("fecha"):
        return False
    if a.get("minimo") is not None and a.get("unidad") == b.get("unidad") and b.get("minimo") is not None \
            and abs(a["minimo"] - b["minimo"]) <= (0.5 if a.get("unidad") == "CLP" else 0.01):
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
        if e is None and not s.get("fecha") and solo_fechas_pasadas(s.get("texto", ""), today):
            continue                      # aviso con todas sus fechas ya pasadas: no se agrega
        if e is None:
            s.update(enlace=URL, fuente="clasificados.cl", estado="activo", primera_vez=iso, ultima_vez=iso, faltas=0,
                     precio_cierre=None, revision="automática")
            rows.append(s)
            seen.add(s["id"])
            nuevos += 1
        else:
            e["ultima_vez"] = iso
            e["faltas"] = 0
            e["texto"], e["enlace"] = s.get("texto"), URL
            if s.get("pagina"):
                e["pagina"] = s["pagina"]
            seen.add(e["id"])
            if e.get("estado") == "retirado":
                e["estado"] = "activo"
    retirados = 0
    for e in rows:
        e["region_orden"] = REGION_ORDEN.get(e.get("region"), 99)
        propia = e.get("fuente", "clasificados.cl") == "clasificados.cl"      # otras fuentes se actualizan en su propio paso
        if e["id"] not in seen and propia:
            e["faltas"] = e.get("faltas", 0) + 1
        if e.get("fecha") and e["fecha"] < iso:
            e["estado"] = "realizado"
        elif propia and e["id"] not in seen and e.get("faltas", 0) >= FALTAS_PARA_RETIRAR and e.get("estado") == "activo":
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
    for sc_, pg_ in zip(scraped, getattr(fetch_ads, "paginas", [])):
        sc_["pagina"] = pg_
    nuevos, retirados, unicos = merge(doc, scraped, today)
    doc["uf"], doc["uf_fecha"] = uf, uf_fecha
    dic_msg = ""
    try:
        dic = fetch_dicrep(today)
        if not dic:
            raise RuntimeError("DICREP no devolvió remates")
        otras = [r for r in doc["rows"] if r.get("fuente", "clasificados.cl") != "dicrep.gob.cl"]
        dic_msg = " · DICREP: %d lotes leídos, nuevos: %d" % (len(dic), merge_dicrep(doc, dic, today, otras))
    except Exception as exc:          # una fuente adicional no debe impedir guardar la principal
        dic_msg = " · DICREP no se pudo leer (%s)" % exc
        print("AVISO:", dic_msg, file=sys.stderr)
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    msg = "Avisos únicos: %d · nuevos: %d · dejaron de aparecer: %d · total en historial: %d" % (unicos, nuevos, retirados, len(doc["rows"])) + dic_msg
    print(msg)
    summ = os.environ.get("GITHUB_STEP_SUMMARY")
    if summ:
        with open(summ, "a", encoding="utf-8") as f:
            f.write(msg + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
