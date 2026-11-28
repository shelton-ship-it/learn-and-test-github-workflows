"""Integração de ponta a ponta: Scrapy REAL (main.py) -> site de exemplo local -> worker simulado (mesmo contrato do D1) -> API REAL do despachante.
Pré-requisitos: API a correr (BASE=http://localhost:3100) com ADMIN_API_KEY e base migrada+semeada.
    PIPELINE_API=http://localhost:3100 ADMIN_API_KEY=... python3 -m scraper.tests.integration_jobs
Só o worker (Cloudflare/D1) é simulado aqui; a sua lógica tem testes próprios em worker/tests."""
import json
import os
import subprocess
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from scraper.tests import fixtures as fx

ROOT = Path(__file__).resolve().parents[2]
API = os.environ.get('PIPELINE_API', 'http://localhost:3100').rstrip('/')
KEY = os.environ['ADMIN_API_KEY']
STATE = {'prazo_at': '30 dias de calendário'}
SEEN, FINISHED = {}, []


def servir(handler_cls):
    srv = ThreadingHTTPServer(('127.0.0.1', 0), handler_cls)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f'http://127.0.0.1:{srv.server_address[1]}'


PAGES = {}


def montar_paginas():
    PAGES['/'] = fx.listagem([
        ('/2026/11/at-abre-concurso-650-vagas.html', 'Autoridade Tributária abre concurso para 650 vagas'),
        ('/2026/11/assistente-administrativo-empresa-exemplo.html', 'Empresa Exemplo Lda procura Assistente Administrativo'),
        ('/2026/11/como-elaborar-um-cv-profissional.html', 'Como elaborar um CV profissional'),
        ('/2026/11/tecnico-de-vendas-beira.html', 'Técnico de Vendas na Beira'),
        ('/2026/11/aviso-so-imagem.html', 'Aviso de concurso (imagem)'),
    ])
    PAGES['/2026/11/at-abre-concurso-650-vagas.html'] = fx.pagina('Autoridade Tributária abre concurso para 650 vagas', fx.AT_BODY.replace('{PRAZO}', STATE['prazo_at']))
    PAGES['/2026/11/assistente-administrativo-empresa-exemplo.html'] = fx.pagina('Empresa Exemplo Lda procura Assistente Administrativo', fx.PRIVADA_BODY)
    PAGES['/2026/11/como-elaborar-um-cv-profissional.html'] = fx.pagina('Como elaborar um CV profissional', fx.TUTORIAL_BODY)
    PAGES['/2026/11/tecnico-de-vendas-beira.html'] = fx.pagina('Técnico de Vendas na Beira', '<p>Ver descrição.</p>', extra_head=fx.JSONLD_PRIVADA)
    PAGES['/2026/11/aviso-so-imagem.html'] = fx.pagina('Aviso de concurso (imagem)', fx.IMAGEM_BODY)


class Site(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        body = PAGES.get(self.path.split('?')[0])
        self.send_response(200 if body else 404)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write((body or '<html>404</html>').encode())


class Worker(BaseHTTPRequestHandler):
    """Mesmo contrato do worker (/seen/filter, /seen/resolve-doc, /seen/commit, /jobs/*/progress|finish)."""
    def log_message(self, *a): pass

    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers.get('content-length', 0))) or b'{}')
        p = self.path
        out = {}
        if p == '/seen/filter':        # simula fonte 'vagas' com releitura sempre devida
            unseen = [i['key'] for i in b['items'] if SEEN.get(i['key'], {}).get('state') != 'failed3']
            out = {'unseen': unseen, 'seen': []}
        elif p == '/seen/resolve-doc':
            out = {'items': [{'content_key': i['content_key'], 'estado': 'new' if i['content_key'] not in SEEN or not SEEN[i['content_key']].get('hash') else ('unchanged' if SEEN[i['content_key']]['hash'] == i['hash'] else 'changed'), 'catalog_id': None} for i in b['items']]}
        elif p == '/seen/commit':
            for i in b['items']:
                SEEN.setdefault(i['content_key'], {})
                if i['state'] == 'processed':
                    SEEN[i['content_key']].update(state='processed', hash=i.get('content_hash'))
                else:
                    SEEN[i['content_key']].setdefault('state', 'failed')
            out = {'ok': True}
        elif p.endswith('/progress'):
            out = {'ok': True, 'continue': True}
        elif p.endswith('/finish'):
            FINISHED.append(b)
            out = {'ok': True}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(data)


def api(path):
    req = urllib.request.Request(API + path, headers={'x-api-key': KEY})
    return json.loads(urllib.request.urlopen(req).read())


def correr(site, worker, n, extra=None):
    params = {'run_type': 'manual', 'attempt': 1, 'reconcile': False, 'checkpoint': None, 'worker_url': worker,
              'options': {'max_pages': 3, 'max_items': 50, 'delay_ms': 0, 'extract_details': True, 'early_stop_pages': 2, 'config': {'obey_robots': False}, **(extra or {})},
              'source': {'id': 'src_integ', 'url': site + '/', 'host': '127.0.0.1', 'type': 'vagas', 'category': 'geral', 'adapter': 'jobs'}}
    env = dict(os.environ, JOB_ID=f'job_integ_{n}', JOB_PARAMS=json.dumps(params), PIPELINE_API=API, ADMIN_API_KEY=KEY)
    code = "import scraper.netsafe as n; n.check_url = lambda u: u; from scraper import main; main.main()"   # só no teste: permite 127.0.0.1
    r = subprocess.run([sys.executable, '-c', code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    if r.returncode not in (0, None):
        print(r.stdout[-2500:], r.stderr[-2500:])
    return r


def main():
    montar_paginas()
    _, site = servir(Site)
    _, worker = servir(Worker)

    r1 = correr(site, worker, 1)
    f1 = FINISHED[-1]
    print('run 1:', f1['status'], f1['counts'], f1.get('error'))
    assert f1['status'] == 'done', (f1, r1.stdout[-1500:])
    c = f1['counts']
    assert (c['new'], c['failures'], c['skipped']) == (3, 1, 1), c           # AT + privada + vendas; imagem falha; tutorial ignorado

    rev = {v['titulo']: v for v in api('/api/admin/vagas?estado=revisao')['vagas']}
    pub = {v['titulo']: v for v in api('/api/vagas')['vagas']}
    print('em revisão:', sorted(rev), '| publicadas:', sorted(pub))
    at = next(v for t, v in rev.items() if 'Autoridade' in t)
    assert at['tipo'] == 'concurso' and at['estado'] == 'rascunho'            # concurso público nunca se publica sozinho
    assert any('Assistente Administrativo' in t for t in pub), pub            # privada limpa e confiante publica-se
    detalhe = api(f"/api/admin/vagas/{at['id']}")
    ids = [d['id'] for d in detalhe['dados']['docs']]
    assert ids == ['requerimento', 'cv', 'bi', 'certificado', 'militar', 'atestado', 'nuit', 'honra', 'registo'], ids
    assert detalhe['dados']['prazoEm'] == '2026-12-16T21:59:59Z' and detalhe['dados']['contacto']['email'] == 'recrutamento@at.gov.mz'
    assert detalhe['versao'] == 1

    # 2.ª passagem: o aviso da AT é rectificado (45 dias) — só ele deve ir à API
    STATE['prazo_at'] = '45 dias de calendário'
    montar_paginas()
    correr(site, worker, 2)
    f2 = FINISHED[-1]
    print('run 2:', f2['status'], f2['counts'])
    c2 = f2['counts']
    assert f2['status'] == 'done' and (c2['new'], c2.get('updated', 0), c2['duplicates']) == (0, 1, 2), c2
    d2 = api(f"/api/admin/vagas/{at['id']}")
    assert d2['versao'] == 2 and d2['dados']['prazoEm'] == '2026-12-31T21:59:59Z', (d2['versao'], d2['dados'].get('prazoEm'))
    assert [v['versao'] for v in d2['versoes']] == [2, 1]

    # 3.ª passagem sem alterações: nada vai à API
    correr(site, worker, 3)
    c3 = FINISHED[-1]['counts']
    assert (c3['new'], c3.get('updated', 0), c3['duplicates']) == (0, 0, 3), c3

    # sonda (dry_run): mostra o que SERIA enviado, sem escrever na API nem no worker
    antes = len(api('/api/admin/vagas?estado=revisao')['vagas'])
    SEEN.clear()
    correr(site, worker, 4, {'dry_run': True, 'max_pages': 2, 'max_items': 10})
    f4 = FINISHED[-1]
    sm = f4['sample']
    print('sonda:', f4['status'], sm['summary'])
    assert f4['status'] == 'done' and sm['summary']['vagas_normalizadas'] == 3 and sm['summary']['concursos'] == 1, sm['summary']
    assert not SEEN, 'a sonda não escreve no worker'
    at_item = next(i for i in sm['items'] if i['title'].startswith('Autoridade'))
    assert at_item['fields']['por_mapear'] == ['Declaração de bom comportamento cívico'] and 'registo*' in ' '.join(at_item['fields']['docs']).replace('registo* [-/apos_aprovacao]', 'registo*')
    assert len(api('/api/admin/vagas?estado=revisao')['vagas']) == antes, 'a sonda não escreve na API'
    print('hints:', sm['hints'])
    print('✓ integração: scraper real → API real (novo, alterado, inalterado, ignorado, falhado)')


if __name__ == '__main__':
    main()
