"""Adaptador de vagas/concursos. Herda do genérico a descoberta (listagens, paginação, modo automático, selectores) e troca
o detalhe: em vez de magnets, extrai o texto do anúncio, o JSON-LD JobPosting, anexos e o hash do conteúdo.

Configuração (options.config), além da do genérico:
  detail.title          selector do título (omissão: JobPosting > h1/.post-title/.entry-title > og:title)
  detail.body_selector  selector do corpo do anúncio (omissão: .post-body, .entry-content, article, main…)
  entidade, sigla       valores fixos quando o site só publica vagas de uma entidade
  kind_hint             'concurso' | 'privada' quando o texto não tem evidência
"""
import re
import urllib.parse

from parsel import Selector

from .. import classify_vagas
from ..jobs_extract import anexos, content_hash, corpo, jobposting, ld_nodes, parse_iso_ms
from .generic import GenericAdapter

_TITULO_CSS = ('h1.post-title', 'h1.entry-title', '.post-title', 'h1')


class JobsAdapter(GenericAdapter):
    name = 'jobs'
    DATA_PATH = re.compile(r'^\d{4}/\d{2}/[^/]+\.html?$')            # Blogger: /2026/11/titulo.html
    split_entries = staticmethod(classify_vagas.split_entries)

    def _aceita_path(self, segs):
        return bool(self.DATA_PATH.match('/'.join(segs))) or super()._aceita_path(segs)

    # ── detalhe ──────────────────────────────────────────────────────────
    @staticmethod
    def _publicado(sel):
        for css in ('meta[property="article:published_time"]::attr(content)', 'meta[itemprop="datePublished"]::attr(content)', 'time[datetime]::attr(datetime)'):
            ms = parse_iso_ms(sel.css(css).get())
            if ms:
                return ms
        for n in ld_nodes(sel):
            ms = parse_iso_ms(n.get('datePublished'))
            if ms:
                return ms
        return None

    def _titulo(self, sel, jp, site):
        cands = [('json-ld', (jp or {}).get('title'))]
        if self.detail_cfg.get('title'):
            cands.insert(0, ('selector', ' '.join(sel.css(self.detail_cfg['title']).xpath('string(.)').getall()).strip()))
        for css in _TITULO_CSS:
            el = sel.css(css)
            if el:
                cands.append(('h1', re.sub(r'\s+', ' ', el[0].xpath('string(.)').get() or '').strip()))
                break
        cands.append(('og', (sel.css('meta[property="og:title"]::attr(content)').get() or '').strip()))
        cands.append(('title', (sel.css('title::text').get() or '').strip()))
        for origem, t in cands:
            t = re.sub(r'\s+', ' ', t or '').strip()
            if site:                                                    # "Vaga X | NomeDoSite" -> "Vaga X"
                t = re.sub(r'\s*[|–—-]\s*' + re.escape(site) + r'\s*$', '', t, flags=re.I)
            if len(t) >= 8:
                return t, origem
        return None, None

    def parse_detail(self, response, entry):
        sel = Selector(text=response.text)
        jp = jobposting(sel)
        site = (sel.css('meta[property="og:site_name"]::attr(content)').get() or '').strip() or None
        titulo, t_origem = self._titulo(sel, jp, site)
        texto, cont = corpo(sel, self.detail_cfg.get('body_selector'))
        if jp and len(texto) < 200 and len(jp['description']) > len(texto):      # corpo HTML vazio/curto, mas o JSON-LD traz a descrição
            texto = jp['description']
        host = urllib.parse.urlsplit(response.url).netloc.lower()
        pub = self._publicado(sel)
        md = {'title': titulo, 'description': texto[:300] or None, 'year': None, 'tags': [], 'subcategory': None, 'thumb': None, 'terms': [], 'directors': [],
              'cast': [], 'published_at': pub, 'fields': {}, 'provenance': {'title': t_origem}, 'site': {'name': site}, 'year_candidates': {}}
        rec = {'magnets': [], 'labels': {}, 'groups': {}, 'metadata': md,
               'vaga_ok': bool(titulo and len(texto) >= 200), 'texto': texto, 'titulo': titulo, 'jp': jp, 'publicado_ms': pub, 'site': site, 'host': host,
               'hash': content_hash(f'{titulo or ""}\n{texto}'),
               'anexos': anexos(cont, response.url) if self.detail_cfg.get('attachments', True) else []}
        md['_texto'] = texto                                            # lido por page_verdict
        return rec

    def parse_inline(self, response, entry):
        return {'magnets': [], 'labels': {}, 'groups': {}, 'vaga_ok': False, 'metadata': {'title': entry.title, 'provenance': {}, 'site': {}, 'fields': {}, 'year_candidates': {}}}

    def has_content(self, rec):
        return bool(rec.get('vaga_ok'))

    def page_verdict(self, response, md):
        return classify_vagas.page_verdict(md.get('_texto') or '', md.get('title') or '')
