// Lectura de Portal Inmobiliario para la página «Oportunidades en terrenos».
// Se pega en la consola de portalinmobiliario.com (en Chrome, con la pestaña abierta en ese sitio).
// Portal Inmobiliario rechaza las lecturas desde servidores, por eso se ejecuta a mano desde el navegador.
// 1) Lee todas las páginas de parcelas y sitios de cada región. 2) Calcula la mediana de UF/m² por comuna y tramo de tamaño.
// 3) Marca como oportunidad el aviso que está bajo la mediana: 25% o más hasta 2 ha, 50% o más de 2 a 10 ha.
(async () => {
  const UF = 41550, REGIONES = ['los-lagos', 'los-rios'], TIPOS = ['parcela', 'sitio'];
  const num = s => parseFloat(s.replace(/\./g, '').replace(',', '.'));
  const norm = s => (s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().trim();
  const COM = { 'Los Lagos': 'Puerto Montt,Puerto Varas,Osorno,Castro,Ancud,Calbuco,Frutillar,Llanquihue,Quellon,Purranque,Dalcahue,Chonchi,Fresia,Los Muermos,Maullin,Cochamo,Hualaihue,Chaiten,Puyehue,Rio Negro,San Pablo,San Juan de la Costa,Puqueldon,Queilen,Quemchi,Curaco de Velez,Quinchao,Futaleufu,Palena,Puerto Octay',
                'Los Rios': 'Valdivia,La Union,Panguipulli,Rio Bueno,Lanco,Paillaco,Los Lagos,Mariquina,Futrono,Lago Ranco,Corral,Mafil' };
  const comunas = Object.entries(COM).flatMap(([r, l]) => l.split(',').map(c => [c, r]));
  function card(li, path) {
    const a = li.querySelector('a[href*="MLC-"]'); if (!a) return null;
    const id = (a.href.match(/MLC-(\d+)/) || [])[1];
    const q = s => (li.querySelector(s) || {}).innerText || '';
    const cur = q('.poly-price__current .andes-money-amount__currency-symbol'), fr = q('.poly-price__current .andes-money-amount__fraction');
    const uf = fr ? (/UF/i.test(cur) ? num(fr) : num(fr) / UF) : null;
    let m2 = null;
    for (const t of [...li.querySelectorAll('.poly-attributes_list__item')].map(e => e.innerText)) {
      const m = t.match(/([\d\.,]+)\s*(ha|m²|m2)/i); if (m) { m2 = num(m[1]) * (/ha/i.test(m[2]) ? 10000 : 1); break; }
    }
    return { id, title: q('.poly-component__title'), loc: q('.poly-component__location'), uf, m2, path, desde: /\bdesde\b|proyecto/i.test(li.innerText) };
  }
  const rows = [];
  for (const reg of REGIONES) for (const tipo of TIPOS) {
    const path = `/venta/${tipo}/${reg}`;
    for (let k = 0; k < 120; k++) {
      const html = await fetch(location.origin + path + (k ? `_Desde_${1 + 48 * k}_NoIndex_True` : ''), { credentials: 'include' }).then(r => r.text());
      const cs = [...new DOMParser().parseFromString(html, 'text/html').querySelectorAll('li.ui-search-layout__item')].map(li => card(li, path)).filter(Boolean);
      if (!cs.length || (k && rows.some(r => r.id === cs[0].id && r.path === path))) break;
      rows.push(...cs); if (cs.length < 48) break;
      await new Promise(r => setTimeout(r, 350));
    }
  }
  const seen = new Set(), R = rows.filter(r => !seen.has(r.id) && seen.add(r.id));
  R.forEach(r => {
    const last = norm((r.loc.split(',').pop() || '')); const t = norm(r.loc + ' ' + r.title);
    const hit = comunas.find(([c]) => norm(c) === last) || comunas.filter(([c]) => t.includes(norm(c))).sort((a, b) => b[0].length - a[0].length)[0];
    r.comuna = hit && hit[0]; r.region = hit && hit[1]; r.ufm2 = r.uf && r.m2 ? r.uf / r.m2 : null;
    r.lago = /lago|lacustre|volc[aá]n|orilla|ribera|ri[ñn]ihue|rupanco|ranco|calafqu[eé]n|neltume|llanquihue|villarrica|osorno|calbuco/i.test(r.title + ' ' + r.loc);
    const m = r.m2; r.bin = !m ? null : m < 1000 ? '200-1000' : m < 3000 ? '1000-3000' : m < 5000 ? '3000-5000' : m < 10000 ? '5000-10000' : m <= 20000 ? '1-2ha' : m <= 50000 ? '2-5ha' : m <= 100000 ? '5-10ha' : '>10ha';
  });
  // comparables: sin precio «desde»/proyecto, precio y superficie razonables, hasta 10 ha
  const val = R.filter(r => !r.desde && r.uf >= 30 && r.m2 >= 200 && r.ufm2 <= 10 && r.comuna && r.bin && r.bin !== '>10ha');
  const med = a => { const b = [...a].sort((x, y) => x - y), m = b.length >> 1; return b.length % 2 ? b[m] : (b[m - 1] + b[m]) / 2; };
  const G = {}; val.forEach(r => { for (const k of [r.comuna + '|' + r.bin, '*' + r.region + '|' + r.bin]) (G[k] = G[k] || []).push(r.ufm2); });
  const out = [];
  for (const r of val) {
    let g = G[r.comuna + '|' + r.bin], ref = 'comuna';
    if (!g || g.length < 5) { g = G['*' + r.region + '|' + r.bin]; ref = 'región'; if (!g || g.length < 10) continue; }
    const mediana = med(g), umbral = r.m2 <= 20000 ? 0.25 : 0.5, desc = 1 - r.ufm2 / mediana;
    if (desc >= umbral) out.push({ id: r.id, titulo: r.title, uf: r.uf, m2: Math.round(r.m2), comuna: r.comuna, region: r.region, lago: r.lago, desc: Math.round(desc * 100), ref, refN: g.length, refMediana: mediana });
  }
  out.sort((a, b) => b.desc - a.desc);
  window.__oportunidades = { leidos: R.length, validos: val.length, candidatos: out.length, filas: out };
  console.log(window.__oportunidades.leidos, 'leídos;', window.__oportunidades.validos, 'comparables;', out.length, 'oportunidades. Resultado en window.__oportunidades');
})();
