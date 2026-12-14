import re, math, statistics, sys, json

def apply(D):
    PAL = D.get('paletizado')
    S = D.get('supply')
    if not PAL or not S: return {}
    T = PAL['mat']; P = S['params']; prods = S['prod']; KP = P.get('kg_pos', 923); LTR = P['ltr']
    cjs = {str(x['mat']): x.get('total_cajas') or 0 for x in D.get('stock_full', [])}
    fb = {}
    for t in ('CONGELADO', 'VACIO'):
        v = [T[p['mat']]['kgpal'] for p in prods if p['tipo'] == t and p['mat'] in T and T[p['mat']]['ok']]
        fb[t] = round(statistics.median(v)) if v else KP
    cam0 = S['cam']
    if 'dias_libera' not in P:
        P['dias_libera'] = {t: round(((cam0[t]['ocu'] - cam0[t]['pos_proy']) * KP / cam0[t]['vd']) if cam0[t]['vd'] else 0, 2) for t in cam0}
    dias_eq = P['dias_libera']
    kpm = {}
    for p in prods:
        m = p['mat']; info = T.get(m); cj = cjs.get(m, 0); p.pop('cpp_vis', None)
        src = 'sin' if not info else ('ok' if info['ok'] else 'validar')
        kgc = (p['kg'] / cj) if cj else (info['kgc'] if info else 0)
        regla = (PAL.get('regla_cpp') or {}).get(p['tipo']); rs = None
        for r in PAL.get('regla_sku') or []:
            if (not r.get('tipo') or r['tipo'] == p['tipo']) and re.search(r['rx'], p['desc'], re.I) and (not r.get('cat') or re.search(r['cat'], p.get('cat', ''), re.I)):
                rs = r; break
        if rs:
            src = 'regla'; cpp = rs['cpp']; kgpal = cpp * kgc if kgc else fb[p['tipo']]; p['pal_r'] = rs['lbl']
        elif regla:
            src = 'regla'; cpp = regla; kgpal = cpp * kgc if kgc else fb[p['tipo']]
        elif src == 'ok':
            kgpal = info['kgpal']; cpp = info['cpp']
        else:
            kgpal = fb[p['tipo']]; cpp = round(kgpal / kgc) if kgc else None
        p['pal'] = src; p['cpp'] = cpp; p['kgpal'] = round(kgpal); p['kgc'] = round(kgc, 2)
        if src == 'validar': p['cpp_vis'] = info['cpp']
        p['pos'] = max(1, math.ceil(cj / cpp)) if (cpp and cj) else max(1, math.ceil(p['kg'] / kgpal))
        p['peq'] = round(cj / cpp, 2) if (cpp and cj) else round(p['kg'] / kgpal, 2)
        p['pos_q'] = math.ceil(p['q'] / kgpal) if p['q'] > 0 else 0
        p['cj_q'] = math.ceil(p['q'] / kgc) if (p['q'] > 0 and kgc) else 0
        p['est'] = None; p['rampla'] = False
        if not rs: p.pop('pal_r', None)
        kpm[m] = p['kgpal']
    for t, rg in (PAL.get('regla_cpp') or {}).items():
        v = [p['kgpal'] for p in prods if p['tipo'] == t]
        if v: fb[t] = round(statistics.median(v))
    cam = {}
    for t in ('CONGELADO', 'VACIO'):
        L = [p for p in prods if p['tipo'] == t]
        ocu = sum(p['pos'] for p in L); vd = round(sum(p['vd'] for p in L), 1); ssum = round(sum(p['ss'] for p in L), 1)
        freed = round(sum(min(p['pos'], p['vd'] * dias_eq[t] / p['kgpal']) for p in L))
        pp = max(ocu - freed, 0); cap = (PAL.get('cap') or {}).get(t) or cam0[t]['cap']
        P['cap'][t] = cap
        cam[t] = {'cap': cap, 'ocu': ocu, 'peq': round(sum(p['peq'] for p in L), 1), 'kg': round(sum(p['kg'] for p in L), 1), 'vd': vd,
                  'libre': cap - ocu, 'pos_proy': pp, 'disp_recep': cap - pp, 'ss': ssum,
                  'ss_pos': round(sum(p['ss'] / p['kgpal'] for p in L), 1), 'uso': round(ocu / cap * 100, 1),
                  'cj': sum(cjs.get(p['mat'], 0) for p in L)}
    left = P['rampla_pos']; leftc = {t: max(cam[t]['disp_recep'], 0) for t in cam}; used = {'CONGELADO': 0, 'VACIO': 0}
    for p in sorted([p for p in prods if p['q'] > 0], key=lambda p: -p['prio']):
        if p['pos_q'] <= left and p['pos_q'] <= leftc[p['tipo']]:
            left -= p['pos_q']; leftc[p['tipo']] -= p['pos_q']; used[p['tipo']] += p['pos_q']; p['rampla'] = True
            p['est'] = 'rojo' if p['fwd'] < P['lt'] else 'naranjo' if p['fwd'] < LTR else 'amarillo'
        else:
            p['est'] = 'azul'
    for p in prods:
        if p['est']: continue
        if p['vd'] <= 0: p['est'] = 'sin_venta'
        elif p['fwd'] < P['lt']: p['est'] = 'rojo'
        elif p['fwd'] < LTR: p['est'] = 'naranjo'
        elif p['fwd'] > p['cob_max']: p['est'] = 'morado'
        else: p['est'] = 'verde'
    ordr = {'negro': 0, 'rojo': 1, 'naranjo': 2, 'amarillo': 3, 'azul': 4, 'verde': 5, 'morado': 6, 'sin_venta': 7}
    prods.sort(key=lambda p: (ordr[p['est']], -p['prio'], p['fwd'] if p['fwd'] is not None else 1e9, -p['kg']))
    lib = [p for p in prods if p['est'] in ('morado', 'sin_venta')]
    P['kg_pos_mat'] = kpm; P['kg_pal_tipo'] = fb; P['paletizado'] = {'fecha': PAL['fecha'], 'fuente': PAL['fuente']}
    S['cam'] = cam; S['rampla_pos_usadas'] = used
    S['resumen'] = {'reponer': sum(p['rampla'] for p in prods), 'azul': sum(p['est'] == 'azul' for p in prods),
                    'libera_pos': sum(p['pos'] for p in lib), 'libera_kg': round(sum(p['kg'] for p in lib), 1)}
    S['pal_pend'] = [{'mat': p['mat'], 'desc': p['desc'], 'tipo': p['tipo'], 'kg': p['kg'], 'cj': cjs.get(p['mat'], 0), 'src': p['pal'],
                      'cpp_vis': p.get('cpp_vis')} for p in sorted(prods, key=lambda p: -p['kg']) if p['pal'] not in ('ok', 'regla')]
    return {'fb': fb, 'cam': cam, 'used': used, 'pend': len(S['pal_pend'])}

if __name__ == '__main__':
    path = sys.argv[-1]
    s = open(path, encoding='utf-8').read()
    i = s.index('var D = '); j = s.index('{', i); D, e = json.JSONDecoder().raw_decode(s, j)
    print('paletizado', apply(D))
    s = s[:j] + json.dumps(D, ensure_ascii=False, default=float) + s[e:]
    open(path, 'w', encoding='utf-8').write(s)
