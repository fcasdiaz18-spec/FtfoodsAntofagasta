"""Informe diario AM (solo Felipe): genera diaHTML() del panel en PDF. Se envía lunes, miércoles y viernes a las 8:00
(pedido de Felipe, 18-12-2026) y suma los últimos 2 días hábiles de venta en vez de solo el último.
Usa los mismos secrets SMTP que el reporte semanal. Destinatario: destinatarios.json -> "Todos"."""
import asyncio, json, os, smtplib, ssl, sys, datetime, time
from email.message import EmailMessage
from zoneinfo import ZoneInfo
from playwright.async_api import async_playwright

ROOT = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(ROOT, '..', '..'))
OUT = os.path.join(REPO, '_reportes'); os.makedirs(OUT, exist_ok=True)
DEST = [m for m in json.load(open(os.path.join(ROOT, 'destinatarios.json'), encoding='utf-8')).get('Todos', []) if m and '@' in m]
DRY = os.environ.get('DRY_RUN') == '1'
PANEL_URL = os.environ.get('PANEL_URL', 'https://fcasdiaz18-spec.github.io/ftfoodsantofagasta/')
TZ = ZoneInfo('America/Santiago')

sch = os.environ.get('SCHEDULE', '')
now = datetime.datetime.now(TZ)
PROG = bool(sch and not os.environ.get('FORZAR'))
if PROG:
    off = int(now.utcoffset().total_seconds() // 3600)
    if not sch.startswith('35 %d ' % (7 - off)):
        print('Horario no corresponde a las 7:35 de Chile hoy (%s).' % sch); sys.exit(0)
    if now.weekday() > 4 or not (7 <= now.hour < 13):
        print('Fuera de horario hábil AM en Chile (%s).' % now.isoformat()); sys.exit(0)

# Une los cortes finales hasta juntar 2 días hábiles (solo en memoria, no toca el panel)
JUNTA = '''(N)=>{
  if(!REP_SEM) REP_SEM=repGen(); // lo semanal se calcula con los cortes originales
  var une=function(B,kgs){ var R=diaRecs(B), L=R.slice(), u=L.pop(), d=u.d||1, n=JSON.parse(JSON.stringify(u));
    var add=function(a,b){ for(var k in b){ if(Array.isArray(b[k])){ if(!a[k]) a[k]=b[k].slice(); else b[k].forEach(function(x,i){ if(typeof x==='number') a[k][i]=(a[k][i]||0)+x; }); }
      else if(b[k]&&typeof b[k]==='object'){ if(!a[k]) a[k]={}; add(a[k],b[k]); } else if(typeof b[k]==='number') a[k]=(a[k]||0)+b[k]; } };
    while(d<N&&L.length){ var p=L.pop(); (kgs||['x']).forEach(function(c){ if(p[c]){ if(!n[c]) n[c]={}; add(n[c],p[c]); } }); d+=p.d||1; }
    n.d=d; B.rec=L.concat([n]); return [d,n.f]; };
  return [une(DEM_VEND),une(DEM_VSKU),une(DEM_HIST,['kg','nt','mg'])];
}'''

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={'width': 1200, 'height': 1200}, device_scale_factor=2)
        errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
        await pg.add_init_script("window.__FAKEUSER__='felipe.castillo@ftfoods.cl';")
        try:
            import urllib.request
            u = 'https://firestore.googleapis.com/v1/projects/panel-ft-foods/databases/(default)/documents/panel/rampla'
            j = json.loads(urllib.request.urlopen(u, timeout=15).read().decode())['fields']['j']['stringValue']
            await pg.add_init_script('window.__RAMPLA_FS__=' + j + ';')
            print('rampla Firebase ok')
        except Exception as e: print('rampla Firebase no disponible:', e)
        async def fb(r):
            if 'app-compat' in r.request.url: await r.fulfill(path=os.path.join(ROOT, 'fbstub.js'), content_type='application/javascript')
            else: await r.fulfill(body='', content_type='application/javascript')
        await pg.route('**/firebase-*', fb)
        await pg.goto('file://' + os.path.join(REPO, 'index.html')); await pg.wait_for_timeout(3000)
        await pg.wait_for_timeout(1500)
        foto = None
        try:
            el = await pg.query_selector('.gauge-panel')
            if el: foto = await el.screenshot(type='png')
        except Exception as e: print('sin foto', e)
        print('venta acumulada (días, fecha):', await pg.evaluate(JUNTA, 2))
        info = await pg.evaluate("({f:D.kpis.fecha, body:diaHTML(), css:[].slice.call(document.querySelectorAll('style')).map(function(s){return s.textContent;}).join('\\n')})")
        html = ('<!doctype html><html><head><meta charset="utf-8"><style>' + info['css'] +
                '\nbody{background:#fff;margin:0;font-family:Inter,Arial,sans-serif;zoom:.8}.cm-kc,.xt tr,.cm-ins,.cm-k,.cm-g2{break-inside:avoid}.cm-card{break-inside:avoid;margin-bottom:7px;padding:8px 10px}.cm-card.brk{break-inside:auto}.cm-card h4{break-after:avoid}.xt thead{display:table-header-group}</style></head><body>' + info['body'].replace('Informe diario', 'Informe de avance').replace('Último corte', 'Últimos 2 días').replace('último corte (2 días)', 'últimos 2 días').replace('Ritmo último día', 'Ritmo 2 días').replace('último corte', 'últimos 2 días') + '</body></html>')
        pp = await b.new_page(); await pp.set_content(html); await pp.wait_for_timeout(400)
        fn = os.path.join(OUT, 'Informe de avance %s-Sucursal Antofagasta.pdf' % now.strftime('%d-%m-%Y'))
        await pp.pdf(path=fn, format='A4', print_background=True, margin={'top': '8mm', 'bottom': '8mm', 'left': '8mm', 'right': '8mm'})
        await b.close()
        if errs: print('errores en el panel:', errs[:5])
        return info['f'], fn, foto

fdat, fn, FOTO = asyncio.run(main())
print('Informe diario, venta al', fdat, '->', DEST, fn)
if DRY or not DEST:
    print('DRY_RUN o sin destinatario: no se envía.'); sys.exit(0)
H, U, P = os.environ.get('SMTP_HOST'), os.environ.get('SMTP_USER'), os.environ.get('SMTP_PASS')
if not (H and U and P):
    print('Faltan los secrets SMTP.'); sys.exit(1)
FROM = os.environ.get('SMTP_FROM') or U
port = int(os.environ.get('SMTP_PORT') or 587)
if PROG:
    obj = datetime.datetime.now(TZ).replace(hour=8, minute=0, second=0, microsecond=0)
    w = (obj - datetime.datetime.now(TZ)).total_seconds()
    if w > 0: print('Esperando %d s para enviar a las 8:00' % w); time.sleep(w)
DIAS = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']
MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']
hoy = datetime.datetime.now(TZ); fecha_txt = '%s %d de %s' % (DIAS[hoy.weekday()], hoy.day, MESES[hoy.month - 1])
m = EmailMessage()
m['Subject'] = '☀️ Informe de avance · %s · venta al %s' % (fecha_txt, fdat)
m['From'] = FROM; m['To'] = ', '.join(DEST)
m.set_content('¡Buenos días Felipe! ☕\n\nTe dejo el informe de avance (%s, venta al %s): venta de los últimos 2 días vs tendencia, foco del concurso, stock, ventas explosivas y oportunidades perdidas.\n'
              'Va adjunto en PDF. Panel: %s\n\nFT Foods Antofagasta' % (fecha_txt, fdat, PANEL_URL))
FOTO_H = ('<p><b>📈 Proyección de resultados al %s</b><br><img src="cid:proyfoto" alt="Proyección de resultados" style="max-width:100%%;border:1px solid #EAE3DC;border-radius:10px"></p>' % fdat) if FOTO else ''
HTML = ('<div style="font-family:Arial,sans-serif;font-size:14px;color:#241F1F"><p><b>¡Buenos días Felipe!</b> ☕</p>'
        '<p>Te dejo el <b>informe de avance</b> (%s · venta al %s): venta de los últimos 2 días vs tendencia, foco del concurso, stock, ventas explosivas y oportunidades perdidas para citar y llamar a los vendedores.</p>'
        '__FOTO__<p>📎 Va adjunto en PDF.</p><p>👉 <a href="%s" style="background:#9C1C1C;color:#fff;padding:9px 16px;border-radius:8px;text-decoration:none;font-weight:bold">ABRIR PANEL COMERCIAL</a></p>'
        '<p><b>FT Foods Antofagasta</b></p></div>') % (fecha_txt, fdat, PANEL_URL)
m.add_alternative(HTML.replace('__FOTO__', FOTO_H), subtype='html')
if FOTO: m.get_payload()[1].add_related(FOTO, 'image', 'png', cid='<proyfoto>')
m.add_attachment(open(fn, 'rb').read(), maintype='application', subtype='pdf', filename=os.path.basename(fn))
ctx = ssl.create_default_context()
srv = smtplib.SMTP_SSL(H, port, context=ctx) if port == 465 else smtplib.SMTP(H, port)
if port != 465: srv.starttls(context=ctx)
srv.login(U, P); srv.send_message(m); srv.quit()
print('enviado', DEST)
