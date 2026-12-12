"""Reporte semanal de los lunes: genera el reporte de cada vendedor desde el panel (index.html) y lo envía por correo.
Variables (secrets del repo): SMTP_HOST, SMTP_PORT (587), SMTP_USER, SMTP_PASS, SMTP_FROM (opcional), DRY_RUN=1 para solo generar.
Destinatarios: .github/reportes/destinatarios.json"""
import asyncio, json, os, smtplib, ssl, sys, datetime
from email.message import EmailMessage
from zoneinfo import ZoneInfo
from playwright.async_api import async_playwright

ROOT = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(ROOT, '..', '..'))
OUT = os.path.join(REPO, '_reportes'); os.makedirs(OUT, exist_ok=True)
DEST = json.load(open(os.path.join(ROOT, 'destinatarios.json'), encoding='utf-8'))
DRY = os.environ.get('DRY_RUN') == '1'
PANEL_URL = os.environ.get('PANEL_URL', 'https://fcasdiaz18-spec.github.io/ftfoodsantofagasta/')

# Programado 10:35 y 11:35 UTC: solo corre el que cae a las 7:35 en Chile (verano o invierno); genera y espera a las 8:00 para enviar.
sch = os.environ.get('SCHEDULE', '')
now = datetime.datetime.now(ZoneInfo('America/Santiago'))
PROG = bool(sch and not os.environ.get('FORZAR'))
if PROG:
    off = int(now.utcoffset().total_seconds() // 3600)  # -3 verano, -4 invierno
    hora_utc = 7 - off
    if not sch.startswith('35 %d ' % hora_utc):
        print('Este horario no corresponde a las 7:35 de Chile hoy (%s). Nada que hacer.' % sch); sys.exit(0)
    if now.weekday() != 0 or not (7 <= now.hour < 13):
        print('GitHub disparó el programa fuera del lunes AM en Chile (%s). Nada que hacer.' % now.isoformat()); sys.exit(0)

JS_ALL = """(v)=>{ var tabs=['res','metas','cli','cc','prod']; if(v==='Todos') tabs.push('eq'); var out='';
  tabs.forEach(function(t){ wkTab=t; repHTML._v=v; var h=repHTML(v); var d=document.createElement('div'); d.innerHTML=h;
    d.querySelectorAll('.cm-tabs').forEach(function(x){x.remove();}); if(t!=='res') d.querySelectorAll('.cm-hd').forEach(function(x){x.remove();});
    out+='<div class="pg">'+d.innerHTML+'</div>'; }); return out; }"""

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={'width': 900, 'height': 1200})
        errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
        await pg.add_init_script("window.__FAKEUSER__='felipe.castillo@ftfoods.cl';")
        async def fb(r):
            if 'app-compat' in r.request.url: await r.fulfill(path=os.path.join(ROOT, 'fbstub.js'), content_type='application/javascript')
            else: await r.fulfill(body='', content_type='application/javascript')
        await pg.route('**/firebase-*', fb)
        await pg.goto('file://' + os.path.join(REPO, 'index.html')); await pg.wait_for_timeout(3000)
        await pg.evaluate("try{ if(!REP_SEM) REP_SEM=repGen(); }catch(e){}")
        info = await pg.evaluate("({t:REP_SEM.titulo, f:(D.kpis||{}).fecha, sem:(function(){var p=String(D.kpis.fecha).split('-'),f=new Date(+p[2],+p[1]-1,+p[0]),l=repLunes(f);return 'Semana '+repWk(l)+' · Lunes '+l.getDate()+'-'+('0'+(l.getMonth()+1)).slice(-2)+'-'+l.getFullYear()+' al '+D.kpis.fecha;})(), css:[].slice.call(document.querySelectorAll('style')).map(function(s){return s.textContent;}).join('\\n')})")
        res = []
        for v, mails in DEST.items():
            if v.startswith('_'): continue
            mails = [m for m in mails if m and '@' in m]
            if not mails: continue
            body = await pg.evaluate(JS_ALL, v)
            html = ('<!doctype html><html><head><meta charset="utf-8"><style>' + info['css'] +
                    '\nbody{background:#fff;margin:0;font-family:Inter,Arial,sans-serif}.pg{page-break-after:always;padding:4px}.pg:last-child{page-break-after:auto}</style></head><body>' + body + '</body></html>')
            pp = await b.new_page(); await pp.set_content(html); await pp.wait_for_timeout(400)
            fn = os.path.join(OUT, 'Gestión %s-%s.pdf' % (info['sem'].split(' · ')[0], 'Sucursal Antofagasta' if v == 'Todos' else v))
            await pp.pdf(path=fn, format='A4', print_background=True, margin={'top': '8mm', 'bottom': '8mm', 'left': '8mm', 'right': '8mm'})
            await pp.close()
            res.append((v, mails, fn))
        await b.close()
        if errs: print('errores en el panel:', errs[:5])
        return info, res

info, res = asyncio.run(main())
print('Reporte', info['t'], 'datos al', info['f'], '->', [(v, m) for v, m, _ in res])
if DRY:
    print('DRY_RUN: PDFs en', OUT); sys.exit(0)
H, U, P = os.environ.get('SMTP_HOST'), os.environ.get('SMTP_USER'), os.environ.get('SMTP_PASS')
if not (H and U and P):
    print('Faltan los secrets SMTP_HOST / SMTP_USER / SMTP_PASS: no se envió nada.'); sys.exit(1)
FROM = os.environ.get('SMTP_FROM') or U
if PROG:  # enviar a las 8:00 en punto (hora de Chile)
    import time
    obj = datetime.datetime.now(ZoneInfo('America/Santiago')).replace(hour=8, minute=0, second=0, microsecond=0)
    w = (obj - datetime.datetime.now(ZoneInfo('America/Santiago'))).total_seconds()
    if w > 0: print('Esperando %d s para enviar a las 8:00' % w); time.sleep(w)
port = int(os.environ.get('SMTP_PORT') or 587)
ctx = ssl.create_default_context()
srv = smtplib.SMTP_SSL(H, port, context=ctx) if port == 465 else smtplib.SMTP(H, port)
if port != 465: srv.starttls(context=ctx)
srv.login(U, P)
for v, mails, fn in res:
    nom = 'Felipe' if v == 'Todos' else v.split(' ')[0]
    m = EmailMessage()
    m['Subject'] = 'Reporte semanal FT Foods Antofagasta · %s' % info['sem']
    m['From'] = FROM; m['To'] = ', '.join(mails)
    L1 = ('Te dejamos el reporte semanal (%s) para partir la semana revisando tu rendimiento, cumplimiento de metas, bonos de gestión, '
          'cuentas corrientes de tu cartera de clientes y oportunidades para gestionar mayor venta en todas las categorías de productos.') % info['sem']
    L2 = 'Va adjunto en PDF. Si necesitas mayor detalle, revisa cada sección del panel para analizar en profundidad.'
    m.set_content('Hola %s,\n\n%s\n\n%s\n%s\n\n¡Buena semana!\nFT Foods Antofagasta' % (nom, L1, L2, PANEL_URL))
    m.add_alternative('<div style="font-family:Arial,sans-serif;font-size:14px;color:#241F1F"><p>Hola <b>%s</b>,</p><p>%s</p><p>%s</p>'
                      '<p><a href="%s" style="background:#9C1C1C;color:#fff;padding:9px 16px;border-radius:8px;text-decoration:none;font-weight:bold">Abrir el panel</a></p><p>¡Buena semana!<br>FT Foods Antofagasta</p></div>' % (nom, L1, L2, PANEL_URL), subtype='html')
    m.add_attachment(open(fn, 'rb').read(), maintype='application', subtype='pdf', filename=os.path.basename(fn))
    srv.send_message(m); print('enviado', v, mails)
srv.quit()
