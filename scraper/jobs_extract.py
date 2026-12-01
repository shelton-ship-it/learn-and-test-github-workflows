"""Extracção para vagas de emprego/concursos: texto do anúncio, JSON-LD JobPosting, prazos, anexos, hash de conteúdo.
Funções puras (sem rede), para poderem ser testadas com HTML de exemplo.

Duas diferenças deliberadas face a extract.py (pensado para filmes):
  * o JSON-LD JobPosting usa `title`/`datePosted`/`validThrough` — o _walk_ld de extract.py ignorava-o;
  * um prazo está sempre no FUTURO, e parse_datetime_ms descarta datas futuras: aqui há um parser próprio.
"""
import hashlib
import html as _html
import json
import re
import unicodedata
import urllib.parse
from datetime import date, datetime, timedelta, timezone

from .extract import _in_chrome
from .texto_limpo import DROP_CLASS, limpar_linha, limpar_texto

MAPUTO = timezone(timedelta(hours=2))      # Moçambique: UTC+2, sem hora de verão


def norm(s):
    """NFKD -> ASCII -> minúsculas, espaços colapsados. É nesta forma que os padrões do catálogo se aplicam."""
    t = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
    return re.sub(r'\s+', ' ', t).strip()


# ── hash de conteúdo ────────────────────────────────────────────────────────────────────────────────────────────
# Sobe este número SEMPRE que o extractor passar a tirar do anúncio algo que antes não tirava (descrição, requisitos, funções…).
# Entra no hash: todas as vagas já vistas passam a "changed" no worker e são reenviadas com os campos novos.
# Sem isto, uma vaga cujo texto não mudou fica "unchanged" para sempre e nunca recebe os dados novos.
EXTRATOR_VERSAO = 'secoes-v5'     # v5: texto sem HTML (JSON-LD codificado em entidades, blocos de anúncios/banners)


def content_hash(text):
    """Estável perante espaços/maiúsculas/acentos; muda quando muda uma palavra ou um número (prazo, documento)."""
    return hashlib.sha256(norm(text).encode()).hexdigest()[:32]


# ── JSON-LD ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _walk(node, out):
    if isinstance(node, list):
        for n in node:
            _walk(n, out)
    elif isinstance(node, dict):
        out.append(node)
        for v in node.values():
            if isinstance(v, (list, dict)):
                _walk(v, out)


def ld_nodes(sel):
    out = []
    for s in sel.css('script[type="application/ld+json"]::text').getall():
        try:
            _walk(json.loads(s), out)
        except (ValueError, TypeError):
            continue
    return out


def _types(o):
    t = o.get('@type')
    return {str(v).lower() for v in (t if isinstance(t, list) else [t]) if isinstance(v, str)}


def _s(v):
    if isinstance(v, dict):
        v = v.get('name') or v.get('@value') or ''
    return re.sub(r'\s+', ' ', _html.unescape(str(v or ''))).strip()


def jobposting(sel):
    """Normaliza o primeiro JobPosting da página (ou None)."""
    node = next((o for o in ld_nodes(sel) if 'jobposting' in _types(o)), None)
    if not node:
        return None
    loc = node.get('jobLocation')
    loc = loc[0] if isinstance(loc, list) and loc else loc
    addr = (loc or {}).get('address') if isinstance(loc, dict) else None
    local = None
    if isinstance(addr, dict):
        local = _s(addr.get('addressRegion') or addr.get('addressLocality'))
    elif isinstance(addr, str):
        local = _s(addr)
    desc = limpar_texto(node.get('description') or '')      # HTML literal OU em entidades (&lt;div&gt;): nunca chega ao texto
    return {
        'title': _s(node.get('title')), 'entidade': _s(node.get('hiringOrganization')), 'local': local or None,
        'posted': parse_iso_ms(node.get('datePosted')), 'valid_through': parse_iso_ms(node.get('validThrough')),
        'employment': _s(node.get('employmentType')), 'education': _s(node.get('educationRequirements')),
        'experience': _s(node.get('experienceRequirements')),
        'description': desc,
    }


def parse_iso_ms(s):
    """ISO / AAAA-MM-DD -> ms UTC. Aceita futuro (prazos). Data sem hora vale o fim do dia em Maputo."""
    s = str(s or '').strip()
    if not s:
        return None
    try:
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', s):
            return _end_of_day_ms(date.fromisoformat(s))
        d = datetime.fromisoformat(s.replace('Z', '+00:00'))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    ms = int(d.timestamp() * 1000)
    return ms if ms >= 946684800000 else None


def _end_of_day_ms(d):
    return int(datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=MAPUTO).timestamp() * 1000)


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ') if ms else None


# ── datas e prazos em português ──────────────────────────────────────────────────────────────────────────────────
MESES = {'janeiro': 1, 'fevereiro': 2, 'marco': 3, 'abril': 4, 'maio': 5, 'junho': 6, 'julho': 7, 'agosto': 8,
         'setembro': 9, 'outubro': 10, 'novembro': 11, 'dezembro': 12}
_DATA_EXT = re.compile(r'\b(\d{1,2})\s*(?:o|º|°)?\s+de\s+(' + '|'.join(MESES) + r')\s+(?:de\s+)?(\d{4})\b')
_DATA_NUM = re.compile(r'\b(\d{1,2})[/.-](\d{1,2})[/.-](20\d{2})\b')
_CUE_PRAZO = re.compile(r'\b(prazo|data limite|ate ao dia|ate o dia|ate dia|ate ao|ate|termina|encerra|submissao ate|candidaturas? ate|ultimo dia)\b')
_CUE_INICIO = re.compile(r'\b(a contar de|a partir de|a partir do dia|inicio|abertura|publicad[oa] em)\b')
_RELATIVO = re.compile(r'\b(\d{1,3})\s*(?:\(\s*[a-z ]+\s*\)\s*)?dias?\s*(uteis|de calendario|corridos|seguidos|consecutivos)?')


def _mk(d, m, y):
    try:
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


def datas_pt(text):
    """[(date, inicio, fim)] de todas as datas por extenso (15 de Dezembro de 2026) ou numéricas (15/12/2026) — sobre texto normalizado."""
    n = norm(text)
    out = []
    for m in _DATA_EXT.finditer(n):
        d = _mk(m.group(1), MESES[m.group(2)], m.group(3))
        if d:
            out.append((d, m.start(), m.end()))
    for m in _DATA_NUM.finditer(n):
        d = _mk(m.group(1), m.group(2), m.group(3))
        if d:
            out.append((d, m.start(), m.end()))
    return sorted(out, key=lambda x: x[1]), n


def prazo_do_texto(text, publicado_ms=None):
    """-> {'prazo_ms', 'abre_ms', 'tipo': 'data'|'relativo'|None, 'trecho', 'candidatos': [...]}.
    'data': uma data precedida de uma expressão de prazo ("até 15 de Dezembro de 2026").
    'relativo': "30 dias de calendário a contar de 16 de Novembro" — calcula-se o dia final (o mais tardio das duas contagens)."""
    datas, n = datas_pt(text)
    res = {'prazo_ms': None, 'abre_ms': None, 'tipo': None, 'trecho': None, 'candidatos': []}

    for d, a, b in datas:                                   # datas com expressão de prazo imediatamente antes
        antes = n[max(0, a - 40):a]
        if _CUE_PRAZO.search(antes) and not _CUE_INICIO.search(antes):
            res['candidatos'].append({'data': d.isoformat(), 'trecho': n[max(0, a - 40):b + 10]})

    rel = None
    for m in _RELATIVO.finditer(n):
        ctx = n[m.start():m.end() + 70]
        if 'contar' in ctx or 'apos a publicacao' in ctx or 'a partir' in ctx:
            rel = (int(m.group(1)), m.group(2) or '', m.start(), ctx)
            break
    if rel:
        dias, tipo_dias, pos, ctx = rel
        base = next((d for d, a, _b in datas if pos <= a <= pos + 70), None)
        if base:
            res['abre_ms'] = _end_of_day_ms(base) - 86_399_000
            # 'a contar de X': conta-se com ou sem o próprio dia X; fica-se com a data mais tardia (não esconder a vaga cedo demais)
            res.update(prazo_ms=_end_of_day_ms(base + timedelta(days=dias)), tipo='relativo', trecho=ctx[:160])
            return res
    if res['candidatos']:
        melhor = max(res['candidatos'], key=lambda c: c['data'])
        d = date.fromisoformat(melhor['data'])
        res.update(prazo_ms=_end_of_day_ms(d), tipo='data', trecho=melhor['trecho'])
    return res


# ── texto do anúncio ─────────────────────────────────────────────────────────────────────────────────────────────
_BLOCK = {'p', 'div', 'section', 'article', 'ul', 'ol', 'table', 'tr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'blockquote', 'pre', 'dl', 'dt', 'dd'}
_DROP = {'script', 'style', 'noscript', 'iframe', 'form', 'svg', 'button', 'nav', 'footer', 'aside', 'header'}
_CONTAINERS = ['[itemprop=articleBody]', '.post-body', '.entry-content', '.td-post-content', '.post-content', '.article-content', 'article', 'main']


def _render(el):
    """Texto de um elemento lxml com quebras de linha nos blocos e '- ' nos itens de lista."""
    import copy
    el = copy.deepcopy(el)
    def _lixo(e):
        return e.tag in _DROP or bool(DROP_CLASS.search(e.get('class') or '') or DROP_CLASS.search(e.get('id') or '') or e.get('data-code') is not None)
    for bad in [e for e in el.iter() if isinstance(e.tag, str) and _lixo(e)]:
        if bad.getparent() is not None:
            par = bad.getparent()
            if bad.tail:                                        # remove() leva o 'tail' consigo: preserva-o
                prev = bad.getprevious()
                if prev is not None:
                    prev.tail = (prev.tail or '') + bad.tail
                else:
                    par.text = (par.text or '') + bad.tail
            par.remove(bad)
    for e in el.iter():
        if not isinstance(e.tag, str):
            continue
        if e.tag == 'br':
            e.tail = '\n' + (e.tail or '')
        elif e.tag == 'li':
            e.text = '\n- ' + (e.text or '')
            e.tail = '\n' + (e.tail or '')
        elif e.tag in ('td', 'th'):
            e.tail = ' | ' + (e.tail or '')
        elif e.tag in _BLOCK:
            e.text = '\n' + (e.text or '')
            e.tail = '\n' + (e.tail or '')
    txt = ''.join(el.itertext())
    txt = _html.unescape(txt).replace('\xa0', ' ')
    txt = limpar_texto(txt) if ('<' in txt or '&' in txt) else txt         # rede de segurança: HTML que tenha sobrado como texto
    lines = [re.sub(r'[ \t]+', ' ', l).strip(' |') for l in txt.split('\n')]
    out, vazio = [], 0
    for l in lines:
        if l:
            out.append(l)
            vazio = 0
        elif vazio == 0 and out:
            out.append('')
            vazio = 1
    return '\n'.join(out).strip()


def corpo(sel, selector=None, min_chars=200):
    """-> (texto, elemento-contentor). Usa o selector configurado; senão o 1.º contentor habitual com texto suficiente.
    Se nenhum chega a `min_chars` devolve o melhor (o chamador decide), para que os anexos de um aviso só-imagem ainda se encontrem."""
    melhor = ('', None)
    for css in ([selector] if selector else []) + _CONTAINERS:
        for el in sel.css(css):
            if _in_chrome(el.root) and css != selector:
                continue
            t = _render(el.root)
            if len(t) >= min_chars:
                return t, el.root
            if melhor[1] is None or len(t) > len(melhor[0]) or (not t and not melhor[0]):
                melhor = (t, el.root)
    return melhor


_ANEXO = re.compile(r'\.(pdf|docx?|odt)(?:$|[?#])', re.I)
_IMG_LIXO = re.compile(r'(icon|logo|avatar|banner|button|emoji|sprite|ads?[-_/]|gravatar|pixel|spacer|share)', re.I)


def anexos(container, base_url, limit=6):
    """Ligações a PDF/Word e imagens do corpo — o aviso oficial costuma estar anexado (ou ser uma imagem)."""
    if container is None:
        return []
    out, seen = [], set()
    for e in container.iter():
        if not isinstance(e.tag, str):
            continue
        if e.tag == 'a' and e.get('href') and _ANEXO.search(e.get('href')):
            url, tipo, texto = urllib.parse.urljoin(base_url, e.get('href').strip()), 'documento', re.sub(r'\s+', ' ', ''.join(e.itertext())).strip()[:120]
        elif e.tag == 'img' and (e.get('src') or e.get('data-src')):
            url = urllib.parse.urljoin(base_url, (e.get('data-src') or e.get('src')).strip())
            if _IMG_LIXO.search(url) or url.startswith('data:'):
                continue
            tipo, texto = 'imagem', (e.get('alt') or '')[:120]
        else:
            continue
        if url.startswith(('http://', 'https://')) and url not in seen:
            seen.add(url)
            out.append({'url': url, 'tipo': tipo, 'texto': texto})
        if len(out) >= limit:
            break
    return out


# ── tipo, canal, entidade, local ─────────────────────────────────────────────────────────────────────────────────
_CONCURSO = [r'concurso publico', r'aviso de abertura', r'concurso de ingresso', r'aparelho do estado', r'funcao publica', r'despacho (de|do) ', r'regulamento geral de ingresso']
_PRIVADA = [r'envi\w+ o seu (cv|curriculo)', r'enviar (o )?(cv|curriculo)', r'candidat\w+ (por|atraves de) (email|e-mail)', r'\bcv\b.{0,40}\b(para|to)\b', r'\blda\b', r'\bs\.?a\.?\b', r'oferta de emprego']


def tipo_da_vaga(text, hint=None):
    """Conservador: qualquer sinal forte de concurso público força 'concurso' (que nunca se publica sem revisão humana)."""
    n = norm(text)
    forte = [p for p in _CONCURSO if re.search(p, n)]
    fraco = [p for p in _PRIVADA if re.search(p, n)]
    if forte:
        return {'tipo': 'concurso', 'evidencia': forte[:4], 'conflito': bool(fraco)}
    if fraco:
        return {'tipo': 'privada', 'evidencia': fraco[:4], 'conflito': False}
    return {'tipo': hint if hint in ('concurso', 'privada') else 'privada', 'evidencia': [], 'conflito': False, 'sem_evidencia': True}


_EMAIL = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}')


def canal_do_texto(text, host=None):
    """-> {'canal', 'contacto', 'evidencia'}; canal None se não se identifica (a vaga fica em revisão)."""
    n = norm(text)
    emails = [e for e in _EMAIL.findall(text or '') if not (host and e.lower().endswith('@' + host.removeprefix('www.')))]
    if emails and re.search(r'(enviar|envie|submeter|submissao|candidatur|remeter|endereco|para o email|e-mail|email)', n):
        return {'canal': 'email', 'contacto': {'email': emails[0].lower()}, 'evidencia': f'email {emails[0].lower()}'}
    if re.search(r'whatsapp', n):
        m = re.search(r'(?:\+?258)?\s?(8[2-7]\d{7})', re.sub(r'[\s-]', '', text or ''))
        return {'canal': 'whatsapp', 'contacto': {'whatsapp': m.group(1)} if m else {}, 'evidencia': 'whatsapp'}
    if re.search(r'(portal|plataforma|website|sitio|link) .{0,60}(candidat|inscri)|candidat\w+ (online|no portal|atraves do portal)|(exclusivamente|por via) electronica|candidat\w+ .{0,60}(atraves d[aeo]s? |no |na )(portal|pagina|site|sitio|plataforma)', n):
        return {'canal': 'portal', 'contacto': {}, 'evidencia': 'portal'}
    if re.search(r'(entreg\w+|submeter)\b.{0,80}\b(sede|secretaria|balcao|recepcao|morada|direccao|direcao)', n):
        return {'canal': 'presencial', 'contacto': {}, 'evidencia': 'entrega presencial'}
    return {'canal': None, 'contacto': {}, 'evidencia': None}


_PROVINCIAS = {'maputo': 'Maputo', 'matola': 'Maputo', 'gaza': 'Gaza', 'xai-xai': 'Gaza', 'inhambane': 'Inhambane', 'maxixe': 'Inhambane',
               'sofala': 'Sofala', 'beira': 'Sofala', 'manica': 'Manica', 'chimoio': 'Manica', 'tete': 'Tete', 'zambezia': 'Zambézia', 'quelimane': 'Zambézia',
               'nampula': 'Nampula', 'nacala': 'Nampula', 'niassa': 'Niassa', 'lichinga': 'Niassa', 'cabo delgado': 'Cabo Delgado', 'pemba': 'Cabo Delgado'}


def provincia_do_texto(title, text):
    for fonte in (norm(title), norm(text)[:1500]):
        if re.search(r'(todo o pais|nivel nacional|todas as provincias)', fonte):
            return 'Nacional'
        for k, v in _PROVINCIAS.items():
            if re.search(r'\b' + re.escape(k) + r'\b', fonte):
                return v
    return None


_ENT_TITULO = re.compile(r'^(.{3,90}?)\s+(?:abre|lan[cç]a|recruta|contrata|precisa|procura|admite|tem vagas?|publica|anuncia|oferece)\b', re.I)
_ENT_LINHA = re.compile(r'^(?:empresa|entidade|organiza[cç][aã]o|empregador|institui[cç][aã]o)\s*[:\-–]\s*(.{3,120})$', re.I | re.M)
_STOP = {'de', 'da', 'do', 'das', 'dos', 'e', 'em', 'para', 'a', 'o'}


def entidade_do_texto(title, text, cfg_entidade=None):
    """-> (entidade, origem). A origem 'config' é a mais fiável; 'titulo' e 'linha' são heurísticas."""
    if cfg_entidade:
        return cfg_entidade, 'config'
    m = _ENT_LINHA.search(text or '')
    if m:
        return m.group(1).strip(' .'), 'linha'
    m = _ENT_TITULO.match((title or '').strip())
    if m:
        return m.group(1).strip(' .–-'), 'titulo'
    return None, None


def sigla_de(entidade):
    par = re.search(r'\(([A-ZÀ-Ý]{2,8})\)', entidade or '')
    if par:                                   # "Autoridade Tributária de Moçambique (AT)" -> AT
        return par.group(1)
    ws = [w for w in re.findall(r'[A-Za-zÀ-ÿ]+', entidade or '') if w.lower() not in _STOP]
    return ''.join(w[0].upper() for w in ws)[:6] if len(ws) > 1 else (ws[0][:6].upper() if ws else '')
