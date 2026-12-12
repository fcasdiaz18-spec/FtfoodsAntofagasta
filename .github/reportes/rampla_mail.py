"""Parsea correos 'Pedido Antofagasta' (JSON de read_resource de Microsoft 365) -> rampla {id,fecha(carga),eta,asunto,de,ot,items:[[mat,desc,cj,centro,nota]]}.
Uso: python3 .github/reportes/rampla_mail.py correo1.json [correo2.json ...] --write index.html  (agrega/actualiza var RAMPLA en el index, sin duplicar por id)"""
import json, re, sys, html, datetime
MESES = {'enero':1,'febrero':2,'marzo':3,'abril':4,'mayo':5,'junio':6,'julio':7,'agosto':8,'septiembre':9,'octubre':10,'noviembre':11,'diciembre':12}
FER = set()  # feriados extra (YYYY-MM-DD) si se requieren
def llega(f):
    d = datetime.date.fromisoformat(f) + datetime.timedelta(days=2)
    while d.weekday() >= 5 or d.isoformat() in FER: d += datetime.timedelta(days=1)
    return d.isoformat()
def txt(x): return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', x))).strip()
def parse(path):
    raw = json.load(open(path)); m = json.loads(raw[0]['text']) if isinstance(raw, list) else raw
    body = m['body']['content']
    k = re.search(r'(<b>\s*De:\s*</b>|<b>\s*From:\s*</b>|De:\s*</b>|From:\s*</b>)', body)
    if k: body = body[:k.start()]
    plain = txt(body); recv = (m.get('receivedDateTime') or m.get('sentDateTime') or '')[:10]
    y = int(recv[:4]) if recv else datetime.date.today().year
    fecha = None
    g = re.search(r'carga[^.:\n]*?(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})', plain, re.I)
    if g: fecha = '%04d-%02d-%02d' % (int(g.group(3)) + (2000 if len(g.group(3)) == 2 else 0), int(g.group(2)), int(g.group(1)))
    if not fecha:
        g = re.search(r'carga[^.:\n]*?(\d{1,2})\s+de\s+([a-záéíóú]+)', plain, re.I)
        if g and g.group(2).lower() in MESES:
            mo = MESES[g.group(2).lower()]; yy = y + (1 if recv and mo < int(recv[5:7]) else 0); fecha = '%04d-%02d-%02d' % (yy, mo, int(g.group(1)))
    if not fecha: fecha = recv
    items = []
    for t in re.findall(r'<table.*?</table>', body, re.S | re.I):
        rows = [[txt(c) for c in re.findall(r'<td.*?</td>', r, re.S | re.I)] for r in re.findall(r'<tr.*?</tr>', t, re.S | re.I)]
        if not rows: continue
        hdr = [h.lower() for h in rows[0]]
        def col(*n):
            for i, h in enumerate(hdr):
                if any(k in h for k in n): return i
            return None
        im, idsc, ic, icen, ipal = col('material'), col('descrip'), col('cantidad'), col('centro'), col('pallet')
        if im is None or ic is None: continue
        for r in rows[1:]:
            if len(r) <= max(im, ic) or not re.match(r'^\d{4,7}$', r[im]): continue
            try: q = int(float(r[ic].replace('.', '').replace(',', '.')))
            except ValueError: continue
            extra = ' '.join(r[len(hdr):]).strip() if len(r) > len(hdr) else ''
            pal = r[ipal] if ipal is not None and ipal < len(r) else ''
            items.append([r[im], r[idsc] if idsc is not None else '', q, r[icen] if icen is not None else '', extra, int(pal) if re.match(r'^\d+$', pal or '') else None])
    # notas fuera de la tabla (p.ej. "Sistema Antiguo") no vienen en celdas: se buscan en la fila
    ots = re.findall(r'OT[^:]*:\s*(\d{8,})', plain)
    import hashlib
    return {'id': 'mail-' + hashlib.md5((m.get('internetMessageId') or m['id']).encode()).hexdigest()[:12], 'fecha': fecha, 'eta': llega(fecha), 'asunto': m.get('subject', ''),
            'de': (m.get('sender') or {}).get('name') or m.get('senderName') or '', 'pallets': (lambda g, p: int(g.group(1)) if g else (sum(int(x) for x in p) or None))(re.search(r'Total Cami[oó]n\s*(\d+)', plain), re.findall(r'(\d+)\s*pallets', plain)), 'nota': ' · '.join(re.findall(r'(Vara\s*\d+|Total Cami[oó]n\s*\d+)', plain)), 'ot': ots, 'recibido': recv, 'items': items}
if __name__ == '__main__':
    files = [a for a in sys.argv[1:] if a.endswith('.json')]
    R = [parse(f) for f in files]
    for r in R: print(r['asunto'], '| carga', r['fecha'], '| llega', r['eta'], '|', len(r['items']), 'SKU', sum(i[2] for i in r['items']), 'cj', r['ot'])
    if '--write' in sys.argv:
        P = sys.argv[sys.argv.index('--write') + 1]; s = open(P, encoding='utf-8').read()
        i = s.index('var RAMPLA = '); j = s.index('{', i); cur, e = json.JSONDecoder().raw_decode(s, j)
        ids = {r['id'] for r in R}; asu = {(r['asunto'], r['fecha']) for r in R}
        cur['rec'] = [r for r in cur['rec'] if r['id'] not in ids and (r['asunto'], r.get('fecha')) not in asu and not r['id'].startswith('2026-12-11-pedido') and not r['id'].startswith('mail-AMP')] + R
        s = s[:j] + json.dumps(cur, ensure_ascii=False) + s[e:]; open(P, 'w', encoding='utf-8').write(s); print('RAMPLA', len(cur['rec']))
