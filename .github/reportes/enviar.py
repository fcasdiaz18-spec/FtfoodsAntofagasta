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
  var N={res:'Resumen de la semana',metas:'Metas y bonos de gestión',cli:'Clientes',cc:'Cuentas corrientes',prod:'Productos y stock',eq:'Equipo'};
  tabs.forEach(function(t){ wkTab=t; repHTML._v=v; var h=repHTML(v); var d=document.createElement('div'); d.innerHTML=h;
    d.querySelectorAll('.cm-tabs').forEach(function(x){x.remove();}); if(t!=='res') d.querySelectorAll('.cm-hd').forEach(function(x){x.remove();});
    out+='<div class="pg">'+(t!=='res'?'<div class="pg-t">'+N[t]+'</div>':'')+d.innerHTML+'</div>'; }); return out; }"""

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={'width': 1200, 'height': 1200}, device_scale_factor=2)
        errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
        await pg.add_init_script("window.__FAKEUSER__='felipe.castillo@ftfoods.cl';")
        async def fb(r):
            if 'app-compat' in r.request.url: await r.fulfill(path=os.path.join(ROOT, 'fbstub.js'), content_type='application/javascript')
            else: await r.fulfill(body='', content_type='application/javascript')
        await pg.route('**/firebase-*', fb)
        await pg.goto('file://' + os.path.join(REPO, 'index.html')); await pg.wait_for_timeout(3000)
        await pg.evaluate("try{ if(!REP_SEM) REP_SEM=repGen(); }catch(e){}")
        info = await pg.evaluate("({t:REP_SEM.titulo, f:(D.kpis||{}).fecha, sem:(function(){var p=String(D.kpis.fecha).split('-'),f=new Date(+p[2],+p[1]-1,+p[0]),l=repLunes(f);return 'Semana '+repWk(l)+' · Lunes '+l.getDate()+'-'+('0'+(l.getMonth()+1)).slice(-2)+'-'+l.getFullYear()+' al '+D.kpis.fecha;})(), css:[].slice.call(document.querySelectorAll('style')).map(function(s){return s.textContent;}).join('\\n')})")
        await pg.wait_for_timeout(1500)
        info['foto'] = None
        try:
            el = await pg.query_selector('.gauge-panel')
            if el: info['foto'] = await el.screenshot(type='png')
        except Exception as e: print('sin foto', e)
        res = []
        for v, mails in DEST.items():
            if v.startswith('_'): continue
            mails = [m for m in mails if m and '@' in m]
            if not mails: continue
            body = await pg.evaluate(JS_ALL, v)
            html = ('<!doctype html><html><head><meta charset="utf-8"><style>' + info['css'] +
                    '\nbody{background:#fff;margin:0;font-family:Inter,Arial,sans-serif;zoom:.78}.pg{padding:2px 4px}.pg-t{font-size:15px;font-weight:800;color:#fff;background:#9C1C1C;border-radius:8px;padding:6px 12px;margin:8px 0 8px;break-after:avoid}.cm-kc,.xt tr,.cm-ins,.cm-row,.cm-k,.cm-g2{break-inside:avoid}.cm-card{break-inside:avoid}.cm-card.brk{break-inside:auto}.cm-card h4{break-after:avoid}.xt thead{display:table-header-group}.cm-card{margin-bottom:7px;padding:8px 10px}.cm-k{gap:7px;margin-bottom:8px}</style></head><body>' + body + '</body></html>')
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
MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']
_fd = datetime.datetime.strptime(info['f'], '%d-%m-%Y').date()
_lu = _fd - datetime.timedelta(days=_fd.weekday()); _vi = _lu + datetime.timedelta(days=4)
_nsem = _lu.isocalendar()[1]
if _lu.month == _vi.month:
    RANGO = 'del lunes %02d al viernes %02d de %s de %d' % (_lu.day, _vi.day, MESES[_vi.month - 1], _vi.year)
elif _lu.year == _vi.year:
    RANGO = 'del lunes %02d de %s al viernes %02d de %s de %d' % (_lu.day, MESES[_lu.month - 1], _vi.day, MESES[_vi.month - 1], _vi.year)
else:
    RANGO = 'del lunes %02d de %s de %d al viernes %02d de %s de %d' % (_lu.day, MESES[_lu.month - 1], _lu.year, _vi.day, MESES[_vi.month - 1], _vi.year)
BULLETS = [('📊', 'Rendimiento y cumplimiento', 'revisión de resultados y avance de tus metas.'),
           ('🏆', 'Bonos de gestión', 'seguimiento de indicadores y oportunidades para alcanzar tus incentivos.'),
           ('💰', 'Cartera de clientes', 'estado de cuentas corrientes y oportunidades de gestión.'),
           ('📈', 'Desarrollo comercial', 'identifica oportunidades para potenciar las ventas en todas nuestras categorías de productos.')]
for v, mails, fn in res:
    nom = 'Felipe' if v == 'Todos' else v.split(' ')[0]
    m = EmailMessage()
    m['Subject'] = 'Reporte Comercial Semanal – Semana %d (%s) · FT Foods Antofagasta' % (_nsem, RANGO)
    m['From'] = FROM; m['To'] = ', '.join(mails)
    txt = ('¡Hola %s! 👋\n\n'
           '🚀 ¡Comenzamos una nueva semana con foco en nuestros resultados y oportunidades de crecimiento!\n\n'
           'Ya tienes disponible tu Reporte Comercial Semanal – Semana %d (%s).\n\n'
           'En este informe encontrarás información clave para evaluar tu gestión y definir tus prioridades comerciales:\n\n'
           + ''.join('%s %s: %s\n' % b for b in BULLETS) +
           '\n📎 Tu reporte va adjunto en PDF. Para profundizar en los indicadores, revisar el detalle de tu gestión y detectar nuevas oportunidades, ingresa directamente a nuestro panel:\n\n'
           '👉 ABRIR PANEL COMERCIAL:\n%s\n\n'
           '💪 ¡Recuerda! Cada semana es una nueva oportunidad para mejorar nuestros resultados, fortalecer la relación con nuestros clientes y seguir creciendo.\n\n'
           '🔥 ¡Vamos con todo por una gran semana!\n\n'
           'FT Foods Antofagasta\nComprometidos con nuestros resultados.') % (nom, _nsem, RANGO, PANEL_URL)
    m.set_content(txt)
    html = ('<div style="font-family:Arial,sans-serif;font-size:14px;line-height:1.5;color:#241F1F;max-width:640px">'
            '<p style="font-size:16px"><b>¡Hola %s!</b> 👋</p>'
            '<p>🚀 <b>¡Comenzamos una nueva semana con foco en nuestros resultados y oportunidades de crecimiento!</b></p>'
            '<p>Ya tienes disponible tu <b>Reporte Comercial Semanal – Semana %d</b> (%s).</p>'
            '<p>En este informe encontrarás información clave para evaluar tu gestión y definir tus prioridades comerciales:</p>'
            + ''.join('<p style="margin:6px 0">%s <b>%s:</b> %s</p>' % b for b in BULLETS) +
            '__FOTO__' +
            '<p style="margin-top:14px">📎 Tu reporte va adjunto en PDF. Para profundizar en los indicadores, revisar el detalle de tu gestión y detectar nuevas oportunidades, ingresa directamente a nuestro panel:</p>'
            '<p>👉 <a href="%s" style="background:#9C1C1C;color:#fff;padding:10px 18px;border-radius:8px;text-decoration:none;font-weight:bold;display:inline-block">ABRIR PANEL COMERCIAL</a><br>'
            '<a href="%s" style="color:#9C1C1C;font-size:12px">%s</a></p>'
            '<p>💪 <b>¡Recuerda!</b> Cada semana es una nueva oportunidad para mejorar nuestros resultados, fortalecer la relación con nuestros clientes y seguir creciendo.</p>'
            '<p>🔥 <b>¡Vamos con todo por una gran semana!</b></p>'
            '<p><b>FT Foods Antofagasta</b><br><i>Comprometidos con nuestros resultados.</i></p></div>') % (nom, _nsem, RANGO, PANEL_URL, PANEL_URL, PANEL_URL)
    html = html.replace('__FOTO__', '<p><b>📈 Proyección de resultados de la sucursal</b><br><img src="cid:proyfoto" alt="Proyección de resultados" style="max-width:100%;border:1px solid #EAE3DC;border-radius:10px"></p>' if (v == 'Todos' and info.get('foto')) else '')
    m.add_alternative(html, subtype='html')
    if v == 'Todos' and info.get('foto'): m.get_payload()[1].add_related(info['foto'], 'image', 'png', cid='<proyfoto>')
    m.add_attachment(open(fn, 'rb').read(), maintype='application', subtype='pdf', filename=os.path.basename(fn))
    srv.send_message(m); print('enviado', v, mails)
srv.quit()
