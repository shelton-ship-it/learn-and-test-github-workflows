"""Job de vagas: o mesmo esqueleto do Job do catálogo (listagem, checkpoint, heartbeat, deadline), mas o resultado de cada página
é uma VAGA normalizada enviada a /api/pipeline/vagas — sem magnets nem thumbnails.

Fluxo de gravação por lote:
  1. worker /seen/resolve-doc  (content_key + hash)  -> new | changed | unchanged
  2. unchanged: só se regista que foi revisto (nada vai à API)
  3. new/changed: normaliza (jobs_normalize) e envia à API; a API decide rascunho/publicada e guarda versões
  4. worker /seen/commit com o hash — a base do "mudou desde a última vez"
"""
import re

from .clients import VagasApi
from .crawler import Job, MAX_API_FAILURES, chunks, finalize_sample
from .jobs_normalize import Catalogo, montar_entrada

_HINT_FILMES = re.compile(r'\b(magnets?|g[eé]neros|ano|trailer|carrossel|miniatura|filmes?|s[eé]ries?|elenco|realizador)\b', re.I)


class JobsJob(Job):
    uses_store = False

    def make_api(self):
        return VagasApi()

    def __init__(self, params, job_id):
        super().__init__(params, job_id)
        self.catalogo = Catalogo.carregar(None if self.dry else self.api)

    # ── normalização de um item do buffer ──────────────────────────────
    def _entrada(self, b):
        r = b['rec']
        return montar_entrada(fonte_id=self.src['id'], url=b['detail_url'], key=b['key'], hash_=r['hash'], texto=r['texto'], titulo=r['titulo'],
                              cat=self.catalogo, cfg=self.cfg, jp=r.get('jp'), publicado_ms=r.get('publicado_ms'), site_nome=r.get('site'), host=r.get('host'))

    @staticmethod
    def _porque_falha(r):
        if not r.get('titulo'):
            return 'sem título'
        if r.get('anexos'):
            return f"texto do anúncio insuficiente ({len(r.get('texto') or '')} caracteres); há {len(r['anexos'])} anexo(s) (PDF/imagem) cujo conteúdo ainda não é lido"
        return f"texto do anúncio insuficiente ({len(r.get('texto') or '')} caracteres): defina detail.body_selector"

    # ── gravação ───────────────────────────────────────────────────────
    def flush(self):
        if self.dry:
            return self._flush_probe()
        sid = self.src['id']
        batch, self.buffer = self.buffer, []
        commits, self.failed_direct = list(self.failed_direct), []

        def falhou(b, why):
            print(f"[item] falhou {b['detail_url']}: {why}")
            self.counts['failures'] += 1
            commits.append({'content_key': b['key'], 'detail_url': b['detail_url'], 'state': 'failed'})

        validos = []
        for b in batch:
            (validos.append(b) if b['rec'].get('vaga_ok') else falhou(b, self._porque_falha(b['rec'])))

        estados = {}
        for part in chunks(validos, 50):
            for r in self.worker.resolve_doc(sid, [{'content_key': b['key'], 'hash': b['rec']['hash'], 'url': b['detail_url']} for b in part]):
                estados[r['content_key']] = r

        a_enviar = []
        for b in validos:
            est = (estados.get(b['key']) or {}).get('estado', 'new')
            if est == 'unchanged':
                self.counts['duplicates'] += 1
                commits.append({'content_key': b['key'], 'detail_url': b['detail_url'], 'state': 'processed', 'content_hash': b['rec']['hash'], 'title': b['rec']['titulo'][:300]})
            else:
                a_enviar.append((b, est))

        infra, erros = set(), {}
        entradas = {b['key']: self._entrada(b)[0] for b, _ in a_enviar}
        pares = [(k, e) for k, e in entradas.items()]
        for i in range(0, len(pares), 50):
            part = pares[i:i + 50]
            try:
                out = self.api.register_vagas([e for _, e in part])
                self.api_failures = 0
                erros.update({x['id']: x.get('error', 'erro') for x in (out.get('errors') or [])})
            except Exception as e:                      # infraestrutura (Next/Turso): não é culpa dos itens; congela o checkpoint
                self.api_failures += 1
                self.api_batches_failed += 1
                self.cp_frozen = True
                msg = str(e)[:200]
                print(f'[api] registo de vagas falhou ({self.api_failures}/{MAX_API_FAILURES}): {msg}')
                code = next((c for c in (400, 401, 403, 404, 413) if f'HTTP {c}' in msg), None)
                if code in (400, 413):
                    self.fatal = f'API de vagas recusou o pedido (HTTP {code}): {msg[:160]}'
                elif code:
                    self.fatal = f'API de vagas respondeu HTTP {code} em {self.api.base}/api/pipeline/vagas — confira PIPELINE_API (sem /api no fim) e ADMIN_API_KEY'
                elif self.api_failures >= MAX_API_FAILURES:
                    self.fatal = f'API de vagas indisponível: {msg}'
                infra |= {k for k, _ in pares[i:]}
                break

        for b, est in a_enviar:
            k = b['key']
            if k in infra:
                continue
            if k in erros:
                falhou(b, f'API recusou a vaga: {erros[k]}')
                continue
            self.counts['updated' if est == 'changed' else 'new'] = self.counts.get('updated' if est == 'changed' else 'new', 0) + 1
            commits.append({'content_key': k, 'detail_url': b['detail_url'], 'state': 'processed', 'content_hash': b['rec']['hash'], 'title': b['rec']['titulo'][:300]})

        for part in chunks(commits, 50):
            self.worker.commit(sid, self.job_id, part)
        if not self.fatal and not self.cp_frozen:
            self.committed_cp = self.candidate_cp if self.candidate_cp is not None else self.committed_cp
        self.heartbeat()

    # ── sonda: o que seria enviado, sem escrever nada ──────────────────
    def _flush_probe(self):
        batch, self.buffer = self.buffer, []
        self.failed_direct = []
        for b in batch:
            r = b['rec']
            if not r.get('vaga_ok'):
                self.counts['failures'] += 1
                self.sample['items'].append(self._item_sonda(b, None, [self._porque_falha(r)]))
                continue
            entrada, avisos = self._entrada(b)
            self.counts['new'] += 1
            self.sample['items'].append(self._item_sonda(b, entrada, avisos))
        self.heartbeat()

    def _item_sonda(self, b, entrada, problemas):
        r, v = b['rec'], (entrada or {}).get('vaga') or {}
        campos = {}
        if entrada:
            campos = {'tipo': v['tipo'], 'entidade': v['entidade'], 'canal': v['canal'], 'contacto': v.get('contacto'), 'prazoEm': v.get('prazoEm'), 'abreEm': v.get('abreEm'),
                      'provincia': v.get('provincia'), 'confianca': entrada['confianca'], 'hash': entrada['hash'],
                      'docs': [f"{d['id']}{'*' if d['obrigatorio'] else ''} [{d.get('forma', '-')}{'/' + d['assinatura'] if d.get('assinatura') else ''}{'/' + d['quando'] if d['quando'] != 'candidatura' else ''}]" for d in v['docs']],
                      'por_mapear': entrada['desconhecidos'], 'anexos': [a['url'] for a in r.get('anexos', [])][:4]}
        return {'detail_url': b['detail_url'], 'title': (r.get('titulo') or '')[:300] or None, 'title_source': (b['md'].get('provenance') or {}).get('title'),
                'type': v.get('tipo'), 'type_source': 'texto', 'type_evidence': [], 'category': self.src['category'], 'year': None, 'year_source': None,
                'published_source': None, 'site': {}, 'description': (r.get('texto') or '')[:600] or None, 'description_length': len(r.get('texto') or ''),
                'description_source': 'corpo', 'trailer': None, 'thumb': None, 'subcategory': None, 'published_at': r.get('publicado_ms'), 'terms': [], 'directors': [],
                'cast': [], 'tags': [], 'fields': campos, 'magnets': [], 'magnets_total': 0, 'invalid_magnets': [], 'problems': problemas}

    def finalize(self, spider):
        """Reaproveita as sugestões de paginação/listagem do finalize_sample e troca as de filmes por um resumo de vagas."""
        sm = finalize_sample(self, spider)
        items = sm['items']
        n = len(items)
        com = [i for i in items if i['fields']]
        sm['summary'] = {
            'itens_extraidos': n, 'com_titulo': sum(1 for i in items if i['title']), 'vagas_normalizadas': len(com),
            'concursos': sum(1 for i in com if i['fields'].get('tipo') == 'concurso'), 'privadas': sum(1 for i in com if i['fields'].get('tipo') == 'privada'),
            'com_prazo': sum(1 for i in com if i['fields'].get('prazoEm')), 'com_canal_email': sum(1 for i in com if i['fields'].get('canal') == 'email'),
            'com_documentos': sum(1 for i in com if i['fields'].get('docs')), 'com_docs_por_mapear': sum(1 for i in com if i['fields'].get('por_mapear')),
            'com_anexos': sum(1 for i in com if i['fields'].get('anexos')),
            'confianca_media': round(sum(i['fields']['confianca'] for i in com) / len(com), 2) if com else None,
            'paginas_lidas': len(sm['pages']), 'motivo_de_paragem': spider.stop_reason or ('fim' if spider.finished else '—'),
        }
        hints = [h for h in sm['hints'] if not _HINT_FILMES.search(h)]
        if n:
            sem_docs = sum(1 for i in com if any('nenhum documento reconhecido' in p for p in i['problems']))
            if sem_docs * 2 >= max(n, 1):
                hints.append(f'{sem_docs} de {n} anúncios sem documentos reconhecidos: confirme detail.body_selector (pode estar a apanhar só o resumo) ou acrescente aliases no catálogo.')
            if sm['summary']['com_prazo'] * 2 < len(com):
                hints.append('Menos de metade dos anúncios trouxe prazo: sem prazo as vagas nunca expiram. Verifique se o texto o indica (ex.: «até 15 de Dezembro de 2026»).')
            if sm['summary']['com_anexos'] and any('anexo' in p for i in items for p in i['problems']):
                hints.append('Há anúncios cujo corpo é só imagem/PDF: a leitura de anexos (PDF/OCR) ainda não está implementada.')
        sm['hints'] = hints
        return sm
