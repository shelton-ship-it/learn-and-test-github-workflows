"""Normalização: texto de um aviso -> vaga no formato da API (/api/pipeline/vagas), com os documentos mapeados para o
CATÁLOGO (ids canónicos). Acontece uma vez, aqui, antes de qualquer cliente ver a vaga.

Camada 1 (este ficheiro): regras determinísticas + aliases do catálogo. Cada documento leva a `citacao` (linha literal do
aviso) para revisão e auditoria. O que nenhum alias reconhece vai em `desconhecidos` -> fila de aliases na API.
"""
import html
import json
import re
from pathlib import Path

from .texto_limpo import limpar_linha, limpar_texto
from .jobs_extract import canal_do_texto, entidade_do_texto, iso, norm, provincia_do_texto, prazo_do_texto, sigla_de, tipo_da_vaga

SEED = Path(__file__).parent / 'data' / 'doc_catalog.seed.json'


class Catalogo:
    def __init__(self, docs, versao='seed'):
        self.versao = versao
        self.docs = {d['id']: d for d in docs}
        self.padroes = [(d['id'], re.compile(p)) for d in docs for p in d.get('aliases', [])]

    @classmethod
    def carregar(cls, api=None):
        """Catálogo vivo da API; se falhar (ou sem API, p.ex. sondas e testes), a cópia semente que vai no repo."""
        if api is not None:
            try:
                r = api.catalogo()
                if r.get('docs'):
                    return cls(r['docs'], r.get('versao', '?'))
            except Exception as e:
                print(f'[catalogo] API indisponível, a usar a semente: {e}')
        return cls(json.loads(SEED.read_text(encoding='utf-8'))['docs'], 'seed')

    def achar(self, linha_norm):
        """[(doc_id, posição)] por ordem de aparição, sem repetir ids."""
        achados = {}
        for did, rx in self.padroes:
            m = rx.search(linha_norm)
            if m and (did not in achados or m.start() < achados[did]):
                achados[did] = m.start()
        return sorted(achados.items(), key=lambda x: x[1])


_CAB_DOCS = re.compile(r'(documentos?\b.{0,40}(apresentar|necessari|exigid|instruir|juntar|anexar|entregar)|documentacao|devem? ser acompanhad|deve(?:ra)? ser instru|instruid[oa] com|acompanhad[oa] (dos|de) seguintes|candidatura (deve|devera) (ser )?(instru|acompanh))')
_FIM_SECAO = re.compile(r'^(como (se )?(candidat|submeter|apresent)|forma de (candidat|submiss)|modo de (candidat|submiss)|prazo|criterios?|metodo|observac|contactos?|local de|disposico|notas?\b|avaliac|requisitos?\b|selecc?ao)')
_ITEM = re.compile(r'^\s*(?:[-•*·]|\(?[a-z0-9]{1,2}[).]|\d+\s*[-–])\s+')
_APOS = re.compile(r'(apos|depois d[ea]).{0,40}(aprovacao|lista|admissao|classificacao|selec+ao)|apenas (os )?(candidatos )?aprovados|aprovados (deverao|devem)')
_CUE_DOC = re.compile(r'\b(certidao|certificado|declaracao|comprovativo|atestado|copia|fotocopia|documento|diploma|recibo|cartao|curriculum|carta)\b')


def _secao(linhas):
    """Índices [ini, fim) da secção de documentos, ou None."""
    for i, l in enumerate(linhas):
        n = norm(l)
        if _CAB_DOCS.search(n) and len(l) < 260:
            j = i + 1
            while j < len(linhas) and j < i + 45:
                nj = norm(linhas[j])
                if j - i > 2 and _FIM_SECAO.match(nj) and not _ITEM.match(linhas[j]):
                    break
                j += 1
            return i, j
    return None


def _spec(did, linha, cat):
    n = norm(linha)
    d = cat.docs[did]
    s = {'id': did, 'obrigatorio': not re.search(r'\b(opcional|facultativ\w+|se (possuir|aplicavel|tiver|for o caso))\b', n), 'quando': 'candidatura', 'citacao': re.sub(r'^\s*(?:[-•*·]|\(?[a-z0-9]{1,2}[).])\s+', '', linha).strip()[:280]}
    if d['tipo'] == 'gerado':
        s['forma'] = 'declaracao' if did == 'honra' else 'gerado'
    elif 'autentic' in n:
        s['forma'] = 'copia_autenticada'
    elif re.search(r'\boriginal\b', n):
        s['forma'] = 'original'
    elif re.search(r'\b(fotocopia|copia)\b', n):
        s['forma'] = 'copia_simples'
    if re.search(r'(assinatura|assinad\w+).{0,40}reconhecid|reconhecid\w+.{0,30}(assinatura|notari)|reconhecimento (da|de) assinatura', n):
        s['assinatura'] = 'reconhecida'
    m = re.search(r'(?:validade|emitid\w+|nao superior|ha menos de|ha mais de)\D{0,25}(\d{1,3})\s*(dias|meses)', n)
    if m:
        v = int(m.group(1)); s['validadeMeses'] = max(1, round(v / 30)) if m.group(2) == 'dias' else min(v, 60)
    if _APOS.search(n):
        s['quando'] = 'apos_aprovacao'
    return s


def extrair_docs(texto, cat):
    """-> {'docs': [...], 'desconhecidos': [...], 'secao': bool}. Regras: ver docstring do módulo."""
    linhas = [l for l in texto.split('\n') if l.strip()]
    sec = _secao(linhas)
    alvo = linhas[sec[0] + 1:sec[1]] if sec else linhas
    docs, vistos, desc = [], set(), []
    for l in alvo:
        n = norm(l)
        achados = cat.achar(n)
        if not achados:
            if sec and _CUE_DOC.search(n) and len(l) < 220 and (_ITEM.match(l) or len(l) < 120):
                desc.append(l.strip(' -•*;.')[:200])
            continue
        ids = [achados[0][0]]
        alts = []
        if achados[0][0] != 'requerimento':        # um requerimento descreve o seu conteúdo (NUIT, CV…): não são documentos à parte
            for did, pos in achados[1:]:
                entre = n[achados[0][1]:pos]
                (alts if re.search(r'\bou\b', entre) and not re.search(r'[;,] ', entre[-12:]) else ids).append(did)
        for k, did in enumerate(ids):
            if did in vistos or did == 'outro':
                continue
            vistos.add(did)
            s = _spec(did, l, cat)
            if k == 0 and alts:
                s['alternativas'] = [a for a in alts if a not in vistos]
                vistos.update(alts)
            docs.append(s)
    if sec:      # documentos "gerados" (requerimento, carta, honra, CV) pedidos em prosa, fora da lista
        for l in linhas:
            n = norm(l)
            if not re.search(r'(dirigid\w+|enviar|apresentar|juntar|anexar|acompanhad\w+|devem?|deve)', n):
                continue
            for did, _ in cat.achar(n):
                if did not in vistos and cat.docs[did]['tipo'] == 'gerado' and did in ('requerimento', 'carta', 'cv', 'honra'):
                    vistos.add(did)
                    docs.append(_spec(did, l, cat))
    for l in linhas:      # documentos exigidos só aos aprovados, ditos em prosa (ex.: AT: registo criminal depois da lista final)
        n = norm(l)
        if not _APOS.search(n):
            continue
        for did, _ in cat.achar(n):
            if did not in vistos and did != 'outro' and cat.docs[did]['tipo'] == 'scan':
                vistos.add(did)
                s = _spec(did, l, cat)
                s['quando'] = 'apos_aprovacao'
                docs.append(s)
    return {'docs': docs, 'desconhecidos': list(dict.fromkeys(desc))[:10], 'secao': bool(sec)}


# ── dados completos do aviso: o site é a casa da vaga, ninguém deve ter de ir à página de origem para a perceber ──────────────
_CAB_REQ = re.compile(r'^(requisitos?( de admissao| gerais| especificos| de candidatura| minimos| do candidato)?|perfil( do candidato| pretendido| desejado)?|habilitacoes( literarias| academicas)?( e experiencia)?|qualificacoes|condicoes de (admissao|candidatura)|o que (procuramos|exigimos|precisamos|necessitamos|precisas|esperamos)|pre-?requisitos|exigencias|competencias( e habilidades| tecnicas| requeridas)?|habilidades( requeridas)?|formacao( e experiencia| academica)?|experiencia( profissional| requerida| minima)?|conhecimentos|quem procuramos|candidato ideal|o candidato (deve|devera|ideal)|requirements?|qualifications?|skills( and experience)?|what you(.ll)? (need|bring)|who you are|minimum requirements?|essential criteria)\b')
_CAB_FUN = re.compile(r'^(principais )?(funcoes|responsabilidades|atribuicoes|tarefas|deveres)\b|^(resumo|sumario) d[ae]s? (principais )?(funcoes|responsabilidades|tarefas|atribuicoes|actividades|atividades)|^(principais )?(actividades|atividades)\b|^descricao d[ae]s? (funcoes|tarefas|actividades|atividades)|^descricao d[ao] (cargo|posto|funcao|trabalho)|^(funcoes|deveres|tarefas) e (responsabilidades|deveres|tarefas|atribuicoes)|^o que (vai|vais|ira|iras) fazer|^no (seu|teu) dia a dia|^(key )?(responsibilities|duties)\b|^job (description|duties)|^what you(.ll)? (do|will do)|^your role|^principais deveres|^a funcao (inclui|compreende)')
_CAB_OUTRA = re.compile(r'^(documentos?\b|documentacao|como (se )?(candidat|submeter|apresent)|forma de|modo de|prazo|criterios?|metodo|observac|contactos?|local de|disposico|notas?\b|avaliac|selecc?ao|beneficios|oferecemos|sobre\b|descricao|requisitos?\b|perfil|habilitac|qualificac|condicoes|funcoes|responsabilidades|atribuicoes|tarefas|deveres|principais|objectiv|objetiv|resumo|sumario|submissao|candidaturas?\b|data limite|envio d|competencias|habilidades|formacao|experiencia|conhecimentos|actividades|atividades|about|how to apply|what we offer|benefits|requirements?|qualifications?|responsibilities|duties|skills)')
_PONTO = re.compile(r'^\s*(?:[-•*·]|\(?[a-z0-9]{1,2}[).]|\d+\s*[-–])\s+')
_PROSA = {'req': re.compile(r'\brequisitos?\b[^:]{0,40}:\s*(\S.{3,10000})$'), 'fun': re.compile(r'\b(funcoes|responsabilidades|atribuicoes)\b[^:]{0,40}:\s*(\S.{3,10000})$')}


def _item_limpo(l):
    return _PONTO.sub('', l).strip(' \t;,.-•*·')[:10000]


_KW_REQ = re.compile(r'\b(requisitos?|habilidades|competencias|qualificacoes|exigencias|requirements?|qualifications?|perfil|habilitacoes)\b')
_KW_FUN = re.compile(r'\b(funcoes|responsabilidades|atribuicoes|tarefas|deveres|actividades|atividades|responsibilities|duties)\b')


def _titulo_com_palavra(l, kw, n):
    """Título que CONTÉM a palavra em qualquer sítio (início, meio ou fim): «Principais Requisitos», «Funções e Requisitos do Cargo»…
    Para não confundir com um ponto da lista («Capacidade de executar tarefas variadas»), só vale se a linha for curta, sem pontuação final
    e escrita como título (todas as palavras com maiúscula) ou terminar em «:»."""
    if _PONTO.match(l) or len(l) > 90 or not kw.search(n):
        return False
    f = l.rstrip()
    if f.endswith(':'):
        return True
    if f[-1:] in ';,.' or len(f.split()) > 8:
        return False
    if re.search(r'\s[–—-]\s', f) and kw.search(norm(re.split(r'\s[–—-]\s', f)[-1])):
        return True                                     # «O que deve cumprir – Requisitos»
    return all(w[0].isupper() for w in f.split() if len(w) > 3 and w[0].isalpha())


def _eh_cabecalho(l, n):
    """Linha sem marcador que abre outra secção. Uma linha que acaba em ; , . é um ponto da lista (ex.: «Habilitação para condução de motociclos;»),
    não um título; sem pontuação final só conta como título se for curta (até 5 palavras) ou acabar em «:»."""
    if _titulo_com_palavra(l, _KW_REQ, n) or _titulo_com_palavra(l, _KW_FUN, n):
        return True
    if not _PONTO.match(l) and len(l) <= 90 and l.isupper() and len(l) >= 6 and l.rstrip()[-1:] not in ';,.':
        return True                                     # linha toda em MAIÚSCULAS = título de outra secção
    if _PONTO.match(l) or len(l) > 90 or not _CAB_OUTRA.match(n):
        return False
    f = l.rstrip()
    if f.endswith(':'):
        return True
    if f[-1:] in ';,.':
        return False
    return len(f.split()) <= 5


def _lista_apos(linhas, cab, prosa, max_itens=200):
    kw = _KW_REQ if cab is _CAB_REQ else _KW_FUN
    """Itens que seguem um título ("Requisitos", "Funções"…) até ao título seguinte. Também apanha a forma em prosa
    "…os requisitos de admissão: 12.ª classe…" (o resto da linha, depois dos dois pontos, vale como um item)."""
    for i, l in enumerate(linhas):
        n = norm(l)
        itens = []
        if (cab.match(n) and (len(l) <= 90 or ':' in l[:70])) or _titulo_com_palavra(l, kw, n):
            resto = l.split(':', 1)[1].strip() if ':' in l[:90] else ''
            if len(resto) >= 4:
                itens.append(_item_limpo(resto))
        elif len(l) <= 10000 and prosa.search(n) and ':' in l:
            it = _item_limpo(l.split(':', 1)[1])
            if it:
                return [it]
            continue
        else:
            continue
        for lj in linhas[i + 1:i + 41]:
            nj = norm(lj)
            if _eh_cabecalho(lj, nj):
                break
            if not _PONTO.match(lj) and len(lj) > 300 and itens:
                break                                   # um parágrafo longo depois de uma lista já é outra coisa
            it = _item_limpo(lj)
            if len(it) >= 3:
                itens.append(it)
            if len(itens) >= max_itens:
                break
        itens = [x for x in itens if x]
        if itens:
            return itens[:max_itens]
    return []


def secoes_do_texto(texto, max_descricao=100000):
    """-> {'descricao': texto limpo do aviso (um parágrafo por linha), 'requisitos': [...], 'funcoes': [...]}. Só o que o aviso diz:
    nada é inventado, e o que não se reconhece fica fora (a descrição completa cobre tudo o resto)."""
    linhas = [re.sub(r'[ \t]+', ' ', l).strip() for l in (texto or '').replace('\r', '').split('\n')]
    linhas = [l for l in linhas if l]
    return {'descricao': '\n'.join(linhas)[:max_descricao], 'requisitos': _lista_apos(linhas, _CAB_REQ, _PROSA['req']), 'funcoes': _lista_apos(linhas, _CAB_FUN, _PROSA['fun'])}


def montar_entrada(*, fonte_id, url, key, hash_, texto, titulo, cat, cfg=None, jp=None, publicado_ms=None, site_nome=None, host=None):
    """Monta a entrada de /api/pipeline/vagas e uma lista de avisos para a sonda. Nunca inventa: o que não se sabe fica por preencher
    e baixa a confiança (a API deixa em revisão)."""
    cfg = cfg or {}
    avisos = []
    titulo = limpar_linha(titulo)                           # "&#8211;" e tags nunca chegam ao catálogo
    texto = limpar_texto(texto)                             # idempotente: texto já limpo passa igual
    tv = tipo_da_vaga(f'{titulo}\n{texto}', cfg.get('kind_hint'))
    if tv.get('sem_evidencia'):
        avisos.append('tipo (concurso/privada) sem evidência no texto: usado o configurado/omissão')
    if tv['conflito']:
        avisos.append('sinais de concurso público e de vaga privada: tratado como concurso (revisão humana)')

    ent, ent_origem = entidade_do_texto(titulo, texto, cfg.get('entidade') or (jp or {}).get('entidade'))
    if not ent:
        ent = site_nome or (host or 'Entidade não identificada')
        avisos.append('entidade não identificada no anúncio: usado o nome do site (rever)')
        ent_origem = 'site'

    ex = extrair_docs(texto, cat)
    docs = ex['docs']
    if not docs:
        docs = [{'id': 'cv', 'obrigatorio': True, 'quando': 'candidatura', 'nota': 'O anúncio não lista documentos: confirma no texto original.'}]
        avisos.append('nenhum documento reconhecido no texto')
    elif not ex['secao']:
        avisos.append('sem secção de documentos: procurado no texto todo')
    if ex['desconhecidos']:
        avisos.append(f"{len(ex['desconhecidos'])} documento(s) por mapear no catálogo")

    cn = canal_do_texto(texto, host)
    canal = cn['canal'] or 'portal'
    if not cn['canal']:
        avisos.append('canal de candidatura não identificado')
    pr = prazo_do_texto(texto)
    prazo_ms = (jp or {}).get('valid_through') or pr['prazo_ms']
    abre_ms = (jp or {}).get('posted') or pr['abre_ms'] or publicado_ms
    if not prazo_ms:
        avisos.append('prazo não identificado')

    conf = 0.40
    conf += 0.25 if (ex['secao'] and len(ex['docs']) >= 2) else 0
    conf += 0.20 if cn['canal'] in ('email', 'whatsapp', 'portal', 'presencial') else 0
    conf += 0.05 if ent_origem in ('config', 'linha', 'titulo') else 0
    conf += 0.10 if prazo_ms else 0
    conf += 0.05 if titulo else 0
    conf -= 0.25 if ex['desconhecidos'] else 0
    conf = round(max(0.0, min(conf, 1.0)), 2)

    notas = []
    if pr.get('trecho') and pr['tipo'] == 'relativo':
        notas.append(f"Prazo calculado a partir de «{pr['trecho']}»: confirma no aviso.")
    if not cn['canal']:
        notas.append('Canal de candidatura não identificado automaticamente.')
    vaga = {
        'tipo': tv['tipo'], 'entidade': ent[:200], 'sigla': (cfg.get('sigla') or sigla_de(ent))[:12], 'titulo': titulo[:300],
        'destinatario': [] if tv['tipo'] == 'concurso' else ['Ao Departamento de Recursos Humanos', ent[:120]],
        'campos': [], 'categorias': [], 'declaracoes': [], 'docs': docs, 'canal': canal, 'fonte': url,
    }
    if cn['contacto']:
        vaga['contacto'] = cn['contacto']
    if canal == 'email' and not (vaga.get('contacto') or {}).get('email'):
        vaga['canal'] = 'portal'
    prov = provincia_do_texto(titulo, texto)
    if prov:
        vaga['provincia'] = prov
    if abre_ms:
        vaga['abreEm'] = iso(abre_ms)
    if prazo_ms:
        vaga['prazoEm'] = iso(prazo_ms)
        vaga['prazo'] = (pr['trecho'] or 'Ver o aviso')[:300] if pr['tipo'] else 'Ver o aviso'
    if notas:
        vaga['notas'] = ' '.join(notas)[:1000]
    sec = secoes_do_texto(texto)
    for k in ('descricao', 'requisitos', 'funcoes'):
        if k != 'descricao':
            sec[k] = [x for x in (limpar_linha(i, 10000) for i in sec[k]) if len(x) >= 3]
        if sec[k]:
            vaga[k] = sec[k]

    entrada = {'fonte_id': fonte_id, 'content_key': key, 'url': url, 'hash': hash_, 'confianca': conf, 'origem': 'regras',
               'desconhecidos': ex['desconhecidos'], 'vaga': vaga}
    return entrada, avisos
