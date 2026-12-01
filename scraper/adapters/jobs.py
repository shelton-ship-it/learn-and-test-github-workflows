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
from ..extract import _in_chrome
from ..texto_limpo import limpar_linha, limpar_texto
from ..jobs_extract import EXTRATOR_VERSAO, anexos, content_hash, corpo, jobposting, ld_nodes, parse_iso_ms
from .generic import Entry, GenericAdapter, canonical

_TITULO_CSS = ('h1.post-title', 'h1.entry-title', '.post-title', 'h1')


class JobsAdapter(GenericAdapter):
    name = 'jobs'
    DATA_PATH = re.compile(r'^\d{4}/\d{2}/[^/]+\.html?$')            # Blogger: /2026/11/titulo.html
    split_entries = staticmethod(classify_vagas.split_entries)

    # Menus, áreas de empresa/candidato, taxonomias e listagens: nunca são o anúncio.
    NAO_VAGA = {'suporte', 'empregadores', 'empregador', 'gestao', 'enviar', 'candidaturas', 'candidatura', 'candidatos', 'candidato', 'painel',
                'empresas', 'empresa', 'artigos', 'artigo', 'blog', 'noticias', 'conta', 'minha-conta', 'perfil', 'registo', 'registar', 'registro',
                'entrar', 'sair', 'pesquisa', 'pesquisar', 'procurar', 'filtro', 'alertas', 'planos', 'precos', 'servicos', 'parceiros', 'ajuda',
                'localizacao', 'localizacoes', 'provincias', 'provincia', 'sectores', 'setores', 'sector', 'setor', 'industrias', 'cv', 'cvs',
                'recrutamento-e-selecao', 'cursos', 'formacao', 'eventos', 'newsletter', 'rss', 'amp', 'comment', 'comentarios', 'cdn-cgi',
                'wp-login.php', 'xmlrpc.php', 'en', 'pt', 'home', 'inicio'}
    PREFIXOS_VAGA = {'vaga', 'vagas', 'emprego', 'empregos', 'job', 'jobs', 'oferta', 'ofertas', 'anuncio', 'anuncios', 'concurso', 'concursos',
                     'recrutamento', 'carreira', 'carreiras', 'careers', 'oportunidade', 'oportunidades', 'offer', 'offers', 'jobdetails', 'detalhe'}

    def _skip_link(self, a):
        if self.cfg.get('allow_chrome'):                                # temas WordPress que põem a lista de vagas num "widget"
            return False
        return _in_chrome(a)                                            # menu/cabeçalho/rodapé/barra lateral não são vagas

    def _aceita_path(self, segs):
        """Caminhos candidatos a anúncio: /vaga/titulo/, /vagas/123-titulo, /2026/11/titulo.html, /titulo-com-varias-palavras/ …"""
        if not segs or len(segs) > 4 or self.cfg.get('link_regex') and not re.search(self.cfg['link_regex'], '/' + '/'.join(segs)):
            return False
        low = [x.lower().removesuffix('.html').removesuffix('.htm') for x in segs]
        if any(x in self.NAO_VAGA or x in self.RESERVED or x.startswith('wp-') or x in ('page', 'category', 'categoria', 'tag', 'author', 'autor') for x in low):
            return False
        if self.DATA_PATH.match('/'.join(segs)):
            return True
        last = low[-1]
        if low[0] in self.PREFIXOS_VAGA and len(low) >= 2:
            return len(last) >= 3 and last not in self.PREFIXOS_VAGA
        # slug "de título": 3+ palavras (2+ hífens) — afasta itens de menu de uma ou duas palavras
        return last.count('-') >= 2 and len(last) >= 12


    def _auto_entries(self, response):
        """Com `link_regex` configurado o utilizador manda: toda a ligação interna cujo caminho case com o regex é uma vaga
        (sem filtro de repetição nem de menus). Sem ele, descoberta automática + diagnóstico nos logs."""
        rx = self.cfg.get('link_regex')
        sel = Selector(text=response.text)
        host = self._host(response.url)
        todas = [a for a in sel.root.iter('a') if (a.get('href') or '').strip()]
        if not rx:
            ent = super()._auto_entries(response)
            print(f'[descoberta] {len(todas)} ligações na página, {len(ent)} aceites (modo automático)')
            return ent
        crx = re.compile(rx)
        by_url = {}
        for a in todas:
            href = a.get('href').strip()
            if href.startswith(('#', 'javascript:', 'mailto:', 'tel:')):
                continue
            url = urllib.parse.urljoin(response.url, href)
            u = urllib.parse.urlsplit(url)
            if self._host(url) != host or not crx.search(u.path):
                continue
            url = canonical(urllib.parse.urlunsplit((u.scheme, u.netloc, u.path, '', '')))
            text = re.sub(r'\s+', ' ', ' '.join(a.itertext())).strip()
            cur = by_url.get(url)
            if cur is None:
                by_url[url] = Entry(key=url, url=url, title=(a.get('title') or text or None) and (a.get('title') or text)[:300])
            elif text and not cur.title:
                cur.title = text[:300]
        print(f'[descoberta] {len(todas)} ligações na página, {len(by_url)} casam com link_regex {rx!r}'
              + (f" (o HTML tem {response.text.count('/vaga/')} ocorrências de '/vaga/')" if '/vaga/' in rx else ''))
        return list(by_url.values())

    def next_page(self, response):
        if self.cfg.get('next_selector'):
            return super().next_page(response)
        return self._auto_next(response)

    _PAG = re.compile(r'([?&](?:jobs_page|page|pg|paged|pagina)=)(\d+)', re.I)

    def _auto_next(self, response):
        n = super()._auto_next(response)
        if n:
            return n
        sel = Selector(text=response.text)
        m = self._PAG.search(response.url)
        cur = int(m.group(2)) if m else 1
        for a in sel.css('a[href]'):
            url = urllib.parse.urljoin(response.url, a.attrib['href'])
            pm = self._PAG.search(url)
            if pm and self._host(url) == self._host(response.url) and int(pm.group(2)) == cur + 1 and urllib.parse.urlsplit(url).path == urllib.parse.urlsplit(response.url).path:
                return url
        return None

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
        texto = limpar_texto(texto)                                     # garantia final: o que segue nunca contém HTML
        titulo = limpar_linha(titulo) or titulo
        host = urllib.parse.urlsplit(response.url).netloc.lower()
        pub = self._publicado(sel)
        md = {'title': titulo, 'description': texto[:300] or None, 'year': None, 'tags': [], 'subcategory': None, 'thumb': None, 'terms': [], 'directors': [],
              'cast': [], 'published_at': pub, 'fields': {}, 'provenance': {'title': t_origem}, 'site': {'name': site}, 'year_candidates': {}}
        rec = {'magnets': [], 'labels': {}, 'groups': {}, 'metadata': md,
               'vaga_ok': bool(titulo and len(texto) >= 200), 'texto': texto, 'titulo': titulo, 'jp': jp, 'publicado_ms': pub, 'site': site, 'host': host,
               'hash': content_hash(f'{EXTRATOR_VERSAO}\n{titulo or ""}\n{texto}'),
               'anexos': anexos(cont, response.url) if self.detail_cfg.get('attachments', True) else []}
        md['_texto'] = texto                                            # lido por page_verdict
        return rec

    def parse_inline(self, response, entry):
        return {'magnets': [], 'labels': {}, 'groups': {}, 'vaga_ok': False, 'metadata': {'title': entry.title, 'provenance': {}, 'site': {}, 'fields': {}, 'year_candidates': {}}}

    def has_content(self, rec):
        return bool(rec.get('vaga_ok'))

    def page_verdict(self, response, md):
        return classify_vagas.page_verdict(md.get('_texto') or '', md.get('title') or '')
