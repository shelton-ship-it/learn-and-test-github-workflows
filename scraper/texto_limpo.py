"""Sanitização de texto de anúncios: HTML (literal OU codificado em entidades) -> texto simples.

Porque existe: alguns sites (WordPress + plugins de vagas) põem o conteúdo do post no JSON-LD `description` com o HTML
codificado em entidades (`&lt;div&gt;…`). Depois de json.loads o texto continua sem nenhum '<' literal, por isso a limpeza
antiga (que só actuava com '<') passava-o e o `unescape` seguinte transformava-o em HTML cru dentro da descrição.

Regras:
  * se o texto tem tags (literais ou em entidades) decodifica-se até 3 vezes e processa-se como HTML;
  * saem sempre, com o conteúdo: script/style/noscript/svg/iframe/form/button/nav/footer/aside/header/template e comentários;
  * saem também blocos de publicidade/promoção/partilha, por classe ou id (Ad Inserter, banners sociais, 'related posts'…);
  * blocos viram linhas, <li> vira '- ', <br> vira quebra; etiquetas órfãs ('</h3>') desaparecem;
  * texto sem HTML passa intacto (idempotente) — só se normalizam espaços.
Função pura, sem rede; é a mesma lógica de lib/limpar-html.js na API (partilham os casos de teste).
"""
import html as _html
import re
from html.parser import HTMLParser

DROP_TAGS = {'script', 'style', 'noscript', 'svg', 'iframe', 'form', 'button', 'nav', 'footer', 'aside', 'header', 'template', 'select', 'textarea'}
VOID = {'br', 'hr', 'img', 'input', 'meta', 'link', 'source', 'wbr', 'area', 'base', 'col', 'embed', 'param', 'track'}
BLOCK = {'p', 'div', 'section', 'article', 'ul', 'ol', 'table', 'tr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'blockquote', 'pre', 'dl', 'dt', 'dd', 'figure', 'figcaption', 'hr'}
# classes/ids de blocos que NÃO são o anúncio: publicidade (Ad Inserter/AdSense), banners de redes sociais, partilha, relacionados
DROP_CLASS = re.compile(
    r'(^|[\s_-])(code-block|ai-viewports?|ai-insert\w*|adsbygoogle|advert\w*|google-auto-placed|cais-social\w*|social-(banner|share|links?)|'
    r'share(daddy|-buttons?)?|addtoany\w*|a2a_\w+|jp-relatedposts|related-posts?|yarpp\w*|wp-block-(buttons?|social-links)|'
    r'newsletter(-\w+)?|breadcrumbs?|post-navigation|comments?-area)($|[\s_-])', re.I)
_TAG_LIKE = re.compile(r'</?[a-zA-Z][^<>]{0,2000}>|<!--')
_TAG_ENC = re.compile(r'&(?:lt|#0*60|#x0*3c);\s*(?:/|!--)?\s*[a-zA-Z]', re.I)
_ENTIDADE = re.compile(r'&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[a-zA-Z][a-zA-Z0-9]{1,8});')


def tem_html(s):
    """True se o texto tem tags (literais ou codificadas), comentários ou entidades numéricas/nomeadas por decodificar."""
    s = s or ''
    return bool(_TAG_LIKE.search(s) or _TAG_ENC.search(s) or _ENTIDADE.search(s))


class _Texto(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.pilha = []          # tags abertas (para saber quando fecha o bloco ignorado)
        self.ignora = 0          # profundidade a partir da qual tudo se ignora (0 = não ignora)

    def _novo_ignorado(self, tag, attrs):
        if tag in DROP_TAGS:
            return True
        a = dict(attrs)
        return bool(DROP_CLASS.search(a.get('class') or '') or DROP_CLASS.search(a.get('id') or '') or 'data-code' in a or 'data-ai' in a)

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            if not self.ignora:
                self.out.append('\n' if tag in ('br', 'hr') else '')
            return
        self.pilha.append(tag)
        if self.ignora:
            return
        if self._novo_ignorado(tag, attrs):
            self.ignora = len(self.pilha)
            return
        if tag == 'li':
            self.out.append('\n- ')
        elif tag in ('td', 'th'):
            self.out.append(' | ')
        elif tag in BLOCK:
            self.out.append('\n')

    def handle_startendtag(self, tag, attrs):
        if tag in VOID or tag in ('br', 'hr'):
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if tag in self.pilha:                               # fecha até à tag correspondente; etiquetas órfãs ('</h3>') ignoram-se
            while self.pilha:
                t = self.pilha.pop()
                if self.ignora and len(self.pilha) < self.ignora:
                    self.ignora = 0
                if t == tag:
                    break
        if not self.ignora and (tag in BLOCK or tag == 'li'):
            self.out.append('\n')

    def handle_data(self, data):
        if not self.ignora:
            self.out.append(data)

    def handle_comment(self, data):
        pass

    def handle_decl(self, decl):
        pass

    def unknown_decl(self, data):
        pass


def _normalizar(txt):
    """Um parágrafo por linha (contrato com a API), sem linhas em branco; itens de lista ficam como '- item'."""
    txt = txt.replace('\xa0', ' ').replace('\u200b', '').replace('\r', '')
    linhas = [re.sub(r'[ \t]+', ' ', l).strip(' |') for l in txt.split('\n')]
    return '\n'.join(l for l in linhas if l and not re.fullmatch(r'-', l)).strip()


def limpar_texto(s, max_passes=3):
    """Texto simples a partir de HTML (literal ou em entidades). Sem HTML no texto: só normaliza espaços/linhas."""
    t = str(s or '')
    if not t:
        return ''
    for _ in range(max_passes):                              # HTML codificado em entidades -> HTML literal
        if _TAG_LIKE.search(t) or not _TAG_ENC.search(t):
            break
        t = _html.unescape(t)
    if _TAG_LIKE.search(t):
        p = _Texto()
        try:
            p.feed(t)
            p.close()
            t = ''.join(p.out)
        except Exception:                                    # HTML partido: remove as tags à força (nunca deixar passar HTML)
            t = re.sub(r'<!--.*?-->|<(script|style)\b.*?</\1\s*>', ' ', t, flags=re.S | re.I)
            t = re.sub(r'<[^>]*>', ' ', t)
    # entidades que sobraram (numéricas como &#8220; ou nomeadas) — uma única vez: o texto já não é HTML
    for _ in range(2):
        novo = _html.unescape(t)
        if novo == t:
            break
        t = novo
    if _TAG_LIKE.search(t):                                  # a decodificação revelou mais tags (dupla codificação): mais uma volta
        return limpar_texto(t, max_passes=0) if max_passes else _normalizar(re.sub(r'<[^>]*>', ' ', t))
    return _normalizar(t)


def limpar_linha(s, n=None):
    """Uma linha só (títulos, entidades, itens de lista): limpa HTML e achata em espaços."""
    t = re.sub(r'\s+', ' ', limpar_texto(s)).strip()
    t = re.sub(r'^[-•*·]\s+', '', t)
    return t[:n] if n else t
