"""Informe de inventario crítico y FEFO para jefatura y despacho (PDF + correo).
FEFO: se reconstruye con los cortes de stock guardados en el historial de index.html (git), últimos DIAS días.
Quiebre = entre dos cortes salieron cajas de un lote mientras quedaba, desde antes, otro lote del mismo SKU con 7+ días más de estadía.
Uso: python3 .github/reportes/inventario.py [--enviar]   (sin --enviar solo genera el PDF en _reportes/)
Destinatarios: destinatarios_inventario.json. Requiere historial git (fetch-depth >= 150)."""
import asyncio, collections, datetime as dt, html, json, os, re, smtplib, ssl, subprocess, sys
from email.message import EmailMessage
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(ROOT, '..', '..'))
OUT = os.path.join(REPO, '_reportes'); os.makedirs(OUT, exist_ok=True)
DIAS = 7; TOL = 7
PANEL_URL = os.environ.get('PANEL_URL', 'https://fcasdiaz18-spec.github.io/FtfoodsAntofagasta/')
dec = json.JSONDecoder()
def getvar(t, n): return dec.raw_decode(t[t.index('var ' + n + ' = ') + len(n) + 7:])[0]
TXT = open(os.path.join(REPO, 'index.html'), encoding='utf-8').read(); D = getvar(TXT, 'D')
HOY = dt.date.fromisoformat(D['stock_historial']['fechas'][2]); INI = HOY - dt.timedelta(days=DIAS - 1)
LOGO = re.search(r"var FT_LOGO='([^']+)'", TXT).group(1)
TIPO = {p['mat']: p['tipo'] for p in D['supply']['prod']}
LIM = {'VACIO': (45, 75, 10), 'CONGELADO': (120, 250, 20)}  # alerta, crítico, ventana "por pasar"
VD = {p['mat']: (p.get('vd_rec') or p.get('vd') or 0) for p in D['demanda']['prod']}

def lotes(DD):
    a = {}
    for x in DD['stock']:
        o = a.setdefault(x['mat'], {}).setdefault(x['lote'], {'cj': 0, 'kg': 0.0, 'est': 0, 'd': x['desc'], 'fol': []})
        o['cj'] += x['cajas']; o['kg'] += x['kg']; o['est'] = max(o['est'], x['est']); x.get('folio') and o['fol'].append(x['folio'])
    return a
def cortes():
    L = subprocess.run(['git', 'log', '--since=%s' % (INI - dt.timedelta(days=20)).isoformat(), '--reverse', '--format=%h', '--', 'index.html'], cwd=REPO, capture_output=True, text=True).stdout.split()
    C = []
    for h in L:
        t = subprocess.run(['git', 'show', h + ':index.html'], cwd=REPO, capture_output=True, text=True).stdout
        if 'var D = ' not in t: continue
        X = getvar(t, 'D'); a = lotes(X); k = json.dumps({m: {l: v['cj'] for l, v in z.items()} for m, z in a.items()}, sort_keys=True)
        if C and C[-1]['k'] == k: continue
        C.append({'k': k, 'f': dt.date.fromisoformat(X['stock_historial']['fechas'][2]), 'a': a})
    a = lotes(D); k = json.dumps({m: {l: v['cj'] for l, v in z.items()} for m, z in a.items()}, sort_keys=True)
    if not C or C[-1]['k'] != k: C.append({'k': k, 'f': HOY, 'a': a})
    b = [c for c in C if c['f'] < INI][-1:]
    if not b: sys.exit('Historial git incompleto: falta el corte de stock anterior al %s. No se genera el informe para no entregar un FEFO parcial.' % INI)
    return b + [c for c in C if c['f'] >= INI]
def fefo(C):
    R = {}; sal_tot = 0; ev = []
    for A, B in zip(C, C[1:]):
        dd = (B['f'] - A['f']).days
        for m, la in A['a'].items():
            lb = B['a'].get(m, {})
            sal = [(l, v['cj'] - lb.get(l, {'cj': 0})['cj'], v['est'] + dd) for l, v in la.items()]
            sal = [s for s in sal if s[1] > 0]; sal_tot += sum(s[1] for s in sal)
            # lotes antiguos: estaban en el corte anterior y siguen en cámara
            q = [(l, min(v['cj'], lb[l]['cj']), lb[l]['est']) for l, v in la.items() if l in lb]
            mal = [s for s in sal if any(o[2] >= s[2] + TOL for o in q)]
            if not mal: continue
            nmin = min(s[2] for s in mal); viejos = [o for o in q if o[2] >= nmin + TOL]
            r = R.setdefault(m, {'mat': m, 'd': next(iter(la.values()))['d'], 'cj': 0, 'dias': set(), 'dif': 0, 'nmin': 999, 'old': {}, 'est_sal': []})
            n = sum(s[1] for s in mal); r['cj'] += n; r['dias'].add(B['f']); r['est_sal'] += [s[2] for s in mal]
            r['dif'] = max(r['dif'], max(o[2] for o in viejos) - nmin)
            for o in viejos: r['old'][o[0]] = 1
            ev.append((B['f'], m, n))
    hoy = C[-1]['a']
    for r in R.values():
        r['quedan'] = sorted([dict(hoy[r['mat']][l], lote=l) for l in r['old'] if l in hoy.get(r['mat'], {})], key=lambda x: -x['est'])
    return sorted(R.values(), key=lambda r: (not r['quedan'], -r['cj'] * r['dif'])), sal_tot, ev
n0 = lambda x: f'{int(round(x)):,}'.replace(',', '.'); E = html.escape
p1 = lambda x: ('%.1f' % (x * 100)).replace('.', ',')
nom = lambda d: E(re.sub(r'\s+(CON|VAC)(\s.*)?$', '', d)); fd = lambda d: d.strftime('%d-%m')
def criticos():
    cr, px = [], []
    for m, L in lotes(D).items():
        t = TIPO[m]; y, r, w = LIM[t]
        c = sorted([dict(v, lote=l) for l, v in L.items() if v['est'] >= r], key=lambda v: -v['est'])
        if c:
            kg = sum(v['kg'] for v in c)
            cr.append({'mat': m, 'd': c[0]['d'], 't': t, 'r': r, 'L': c, 'cj': sum(v['cj'] for v in c), 'kg': kg, 'est': c[0]['est'], 'dv': kg / VD[m] if VD.get(m) else None})
        for l, v in L.items():
            if 0 < r - v['est'] <= w: px.append({'mat': m, 'd': v['d'], 't': t, 'lote': l, 'cj': v['cj'], 'kg': v['kg'], 'est': v['est'], 'f': r - v['est'], 'fol': v['fol']})
    cr.sort(key=lambda x: -x['kg']); px.sort(key=lambda x: (x['f'], -x['kg'])); return cr, px
def fol(L, k=2):
    u = list(dict.fromkeys(L)); return '<br>'.join(u[:k]) + (f'<br>+{len(u) - k} más' if len(u) > k else '')
def armar():
    C = cortes(); F, tot, ev = fefo(C); cr, px = criticos(); T = {'VACIO': 'Vacío', 'CONGELADO': 'Congelado'}
    cjF = sum(r['cj'] for r in F); pend = [r for r in F if r['quedan']]
    kc = sum(x['kg'] for x in cr); cc = sum(x['cj'] for x in cr); kt = D['stats']['total_kg']; kp = sum(x['kg'] for x in px)
    per = '%s al %s' % (INI.strftime('%d-%m-%Y'), HOY.strftime('%d-%m-%Y'))
    def lote_rows(x):
        s = ''
        for i, l in enumerate(x['L'][:3]): s += f"<div class=l><b>{l['cj']} cj</b> · {l['est']} d · lote {E(l['lote'])}</div>"
        if len(x['L']) > 3: s += f"<div class=l>+{len(x['L']) - 3} lotes · {sum(l['cj'] for l in x['L'][3:])} cj</div>"
        return s
    h = f"""<header><img src="{LOGO}"><div><h1>Inventario crítico y FEFO</h1><p>Sucursal Antofagasta · stock al {HOY.strftime('%d-%m-%Y')} · FEFO del {per}</p></div></header>
<div class=k><div><small>Inventario crítico</small><b>{n0(kc)} kg</b><span>{n0(cc)} cajas en {len(cr)} productos · {p1(kc / kt)}% del stock</span></div>
<div><small>Pasan a crítico pronto</small><b>{n0(kp)} kg</b><span>{n0(sum(x['cj'] for x in px))} cajas en {len({x['mat'] for x in px})} productos</span></div>
<div><small>Salidas sin FEFO</small><b>{n0(cjF)} cajas</b><span>{p1(cjF / tot)}% de {n0(tot)} cajas despachadas</span></div>
<div><small>Lotes antiguos por sacar</small><b>{len(pend)} productos</b><span>todavía con el lote más antiguo en cámara</span></div></div>"""
    h += f"""<h2>1. Qué sacar primero en el próximo despacho</h2><p class=n>Productos donde salieron cajas nuevas y el lote más antiguo sigue en cámara. "Diferencia" son los días de estadía entre ambos. Antes de abrir otro lote del código, despachar el que se indica.</p>
<table><thead><tr><th>SKU</th><th>Producto</th><th class=r>Cajas nuevas que salieron</th><th>Días</th><th class=r>Diferencia</th><th>Sacar primero</th><th>Folio pallet</th></tr></thead><tbody>"""
    for r in [r for r in pend if r['cj'] > 5]:
        q = r['quedan']; y, rr, _ = LIM[TIPO[r['mat']]]
        h += f"<tr><td class=s>{r['mat']}</td><td><b>{nom(r['d'])}</b></td><td class=r>{n0(r['cj'])}</td><td>{', '.join(fd(d) for d in sorted(r['dias']))}</td><td class=r>{r['dif']} d</td><td>" + ''.join(f"<div class=l><b>{x['cj']} cj</b> · <i class={'cr' if x['est'] >= rr else 'al' if x['est'] >= y else 'ok'}>{x['est']} d</i> · lote {E(x['lote'])}</div>" for x in q[:2]) + (f"<div class=l>+{len(q) - 2} lotes</div>" if len(q) > 2 else '') + f"</td><td class=f>{fol(q[0]['fol'])}</td></tr>"
    h += '</tbody></table>'
    men = [r for r in pend if r['cj'] <= 5]
    if men: h += '<p class=n style="margin-top:5px"><b>Casos menores</b> (5 cajas o menos), sacar primero: ' + '; '.join(f"{r['mat']} {nom(r['d'])}, lote {E(r['quedan'][0]['lote'])} ({r['quedan'][0]['cj']} cj, {r['quedan'][0]['est']} d)" for r in men) + '.</p>'
    ok = [r for r in F if not r['quedan']]
    if ok: h += '<p class=n><b>Ya corregidos</b> (el lote antiguo salió después): ' + '; '.join(f"{r['mat']} {nom(r['d'])} ({r['cj']} cj)" for r in ok) + '.</p>'
    h += """<h2>2. Materiales críticos</h2><p class=n>Vacío desde 75 días y congelado desde 250 días de estadía. "Días de venta" es lo que demora en salir lo crítico al ritmo actual.</p>
<table><thead><tr><th>SKU</th><th>Producto</th><th>Cámara</th><th class=r>Cajas</th><th class=r>Kg</th><th class=r>Estadía</th><th class=r>Días de venta</th><th>Lotes críticos</th><th>Folio pallet</th></tr></thead><tbody>"""
    for x in cr: h += f"<tr><td class=s>{x['mat']}</td><td><b>{nom(x['d'])}</b></td><td>{T[x['t']]}</td><td class=r>{n0(x['cj'])}</td><td class=r><b>{n0(x['kg'])}</b></td><td class=r><i class=cr>{x['est']} d</i></td><td class=r>{'sin venta' if x['dv'] is None else 'menos de 1' if x['dv'] < 1 else n0(x['dv'])}</td><td>{lote_rows(x)}</td><td class=f>{fol([f for l in x['L'] for f in l['fol']])}</td></tr>"
    h += f"""</tbody></table><h2>3. Pasan a crítico pronto</h2><p class=n>Vacío en los próximos 10 días y congelado en los próximos 20 días.</p>"""
    if px:
        h += "<table><thead><tr><th>SKU</th><th>Producto</th><th>Cámara</th><th>Lote</th><th class=r>Cajas</th><th class=r>Kg</th><th class=r>Estadía</th><th class=r>Faltan</th><th>Folio pallet</th></tr></thead><tbody>"
        for x in px: h += f"<tr><td class=s>{x['mat']}</td><td><b>{nom(x['d'])}</b></td><td>{T[x['t']]}</td><td>{E(x['lote'])}</td><td class=r>{x['cj']}</td><td class=r>{n0(x['kg'])}</td><td class=r>{x['est']} d</td><td class=r><i class=al>{x['f']} d</i></td><td class=f>{fol(x['fol'])}</td></tr>"
        h += '</tbody></table>'
    else: h += '<p class=n>Ningún lote en esa ventana.</p>'
    dia = collections.Counter()
    for f, m, n in ev: dia[f] += n
    h += f"<p class=m><b>Cómo se mide el FEFO.</b> Se comparan los cortes de stock SAP del período ({', '.join(fd(c['f']) for c in C)}). Cuenta como salida sin FEFO cuando baja un lote y otro del mismo código, con 7 o más días más de estadía, ya estaba en cámara y quedó. Cajas por corte: {', '.join(fd(f) + ': ' + str(n) for f, n in sorted(dia.items()))}. Un pedido de lote específico, un traspaso o un ajuste de inventario también puede aparecer aquí: en ese caso, informarlo para descartarlo.</p>"
    css = """*{box-sizing:border-box}body{font-family:Inter,Arial,sans-serif;color:#241F1F;margin:0;font-size:9.3px;line-height:1.3}header{display:flex;gap:14px;align-items:center;border-bottom:3px solid #9C1C1C;padding-bottom:8px}header img{height:52px}h1{font-size:20px;margin:0}header p{margin:2px 0 0;color:#666;font-size:11px}
.k{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:10px 0}.k div{border:1px solid #E6DED7;border-radius:8px;padding:7px 9px}.k small{display:block;color:#666;font-size:9.5px}.k b{display:block;font-size:17px;color:#9C1C1C}.k span{color:#666;font-size:9px}
h2{font-size:13px;margin:14px 0 2px;break-after:avoid}.n{margin:0 0 5px;color:#555;break-after:avoid}.m{margin-top:12px;color:#555;border-top:1px solid #E6DED7;padding-top:6px;break-inside:avoid}table{width:100%;border-collapse:collapse}thead{display:table-header-group}th{background:#241F1F;color:#fff;text-align:left;padding:4px 5px;font-size:8.8px}td{padding:3px 5px;border-bottom:1px solid #EEE7E1;vertical-align:top}tr{break-inside:avoid}.r{text-align:right}.s,.f{font-family:monospace;font-size:8.8px;color:#555}.l{white-space:nowrap}i{font-style:normal;font-weight:700}.cr{color:#C00000}.al{color:#9A6500}.ok{color:#2E7D32}"""
    return '<!doctype html><meta charset=utf-8><style>' + css + '</style>' + h, {'kc': kc, 'cc': cc, 'n': len(cr), 'cjF': cjF, 'tot': tot, 'pend': pend, 'F': F, 'cr': cr, 'px': px, 'per': per}
async def pdf(h, fn):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch(); g = await b.new_page(); await g.set_content(h); await g.wait_for_timeout(300)
        await g.pdf(path=fn, format='A4', print_background=True, margin={'top': '9mm', 'bottom': '12mm', 'left': '9mm', 'right': '9mm'}, display_header_footer=True, header_template='<span></span>',
                    footer_template='<div style="font-size:7px;color:#888;width:100%;padding:0 9mm;display:flex;justify-content:space-between"><span>FT Foods Antofagasta · Inventario crítico y FEFO</span><span><span class="pageNumber"></span>/<span class="totalPages"></span></span></div>')
        await b.close()
def correo(S, fn):
    m = EmailMessage(); top = S['pend'][:3]
    m['Subject'] = 'Inventario crítico y FEFO · Antofagasta · %s' % HOY.strftime('%d-%m-%Y')
    # Texto definido por Felipe (16-12-2026). Cifras y prioridades se calculan con el último stock cargado.
    pl = lambda n, a, b: a if n == 1 else b
    cor = lambda d: html.unescape(nom(d)).replace('MOLIDA DE VACUNO', 'MOLIDA VACUNO')
    SIT = ['🔴 %s kg críticos en %d %s.' % (n0(S['kc']), S['n'], pl(S['n'], 'producto', 'productos'))]
    SIT.append('⚠️ %s %s, manteniendo lotes anteriores del mismo código.' % (n0(S['cjF']), pl(S['cjF'], 'caja de lotes más nuevos despachada', 'cajas de lotes más nuevos despachadas')) if S['cjF'] else '✅ Sin salidas fuera de FEFO en los últimos %d días.' % DIAS)
    PRI = ['%s %s: %s cj. | %s días.' % (r['mat'], cor(r['d']), r['quedan'][0]['cj'], r['quedan'][0]['est']) for r in top]
    BL = [('p', 'Hola Katherine, Ana María:'), ('p', '¡Vamos con todo! 💪'),
          ('p', 'Les comparto el informe actualizado de inventario crítico para priorizar la rotación FEFO y evitar que productos antiguos permanezcan en cámara.'),
          ('h', '📊 Situación actual:'), ('l', SIT)]
    if PRI: BL += [('h', '🎯 Prioridades de despacho:'), ('l', PRI)]
    BL += [('p', '📎 El PDF adjunto contiene el detalle de lotes y folios.'),
           ('p', 'Si alguna salida respondió a una solicitud específica de cliente, agradeceré que me lo informen para revisarla.'),
           ('p', '🤝 Cuento con el compromiso de todos para mejorar nuestra rotación, respetar FEFO y evitar pérdidas por antigüedad.'),
           ('p', '¡Muchas gracias por el apoyo!'), ('f', ['Felipe Castillo', 'FT Foods Antofagasta'])]
    t = '\n\n'.join('\n'.join('* ' + x for x in v) if k == 'l' else '\n'.join(v) if k == 'f' else v for k, v in BL)
    hb = ''.join('<ul style="margin:4px 0 14px;padding-left:22px">' + ''.join('<li style="margin:3px 0">%s</li>' % E(x) for x in v) + '</ul>' if k == 'l'
                 else '<p style="margin:14px 0 4px"><b>%s</b></p>' % E(v) if k == 'h' else '<p style="margin:14px 0 0"><b>%s</b><br>%s</p>' % tuple(map(E, v)) if k == 'f'
                 else '<p style="margin:0 0 12px">%s</p>' % E(v) for k, v in BL)
    m.set_content(t); m.add_alternative('<div style="font-family:Calibri,Arial,sans-serif;font-size:15px;line-height:1.45;color:#241F1F;max-width:640px">' + hb + '</div>', subtype='html'); m.add_attachment(open(fn, 'rb').read(), maintype='application', subtype='pdf', filename=os.path.basename(fn)); return m, t
if __name__ == '__main__':
    h, S = armar(); fn = os.path.join(OUT, 'Inventario critico y FEFO %s-Sucursal Antofagasta.pdf' % HOY.strftime('%d-%m-%Y')); asyncio.run(pdf(h, fn)); m, t = correo(S, fn)
    print('PDF', fn, '| críticos', n0(S['kc']), 'kg', S['n'], 'SKU | FEFO', S['cjF'], 'de', S['tot'], '| pendientes', len(S['pend']))
    if '--enviar' not in sys.argv: print(t); sys.exit(0)
    CFG = json.load(open(os.path.join(ROOT, 'destinatarios_inventario.json'), encoding='utf-8')); DEST = [x for x in CFG['para'] if '@' in x]; CC = [x for x in CFG.get('cc', []) if '@' in x]
    if os.environ.get('SOLO_COPIA') == '1': DEST, CC = CC, []  # reenvío solo a Felipe, sin repetirlo a Katherine ni Despacho
    elif os.environ.get('SIN_COPIA') == '1': CC = []  # martes y jueves: solo Katherine y Despacho (Felipe lo recibe lun, mié y vie)
    U = os.environ['SMTP_USER']; m['From'] = os.environ.get('SMTP_FROM') or U; m['To'] = ', '.join(DEST)
    if CC: m['Cc'] = ', '.join(CC)
    port = int(os.environ.get('SMTP_PORT') or 587); ctx = ssl.create_default_context()
    s = smtplib.SMTP_SSL(os.environ['SMTP_HOST'], port, context=ctx) if port == 465 else smtplib.SMTP(os.environ['SMTP_HOST'], port)
    if port != 465: s.starttls(context=ctx)
    s.login(U, os.environ['SMTP_PASS']); s.send_message(m); s.quit(); print('enviado a', len(DEST) + len(CC), 'destinatarios')
