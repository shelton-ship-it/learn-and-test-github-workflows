"""Normalização: texto de um aviso -> vaga no formato da API (/api/pipeline/vagas), com os documentos mapeados para o
CATÁLOGO (ids canónicos). Acontece uma vez, aqui, antes de qualquer cliente ver a vaga.

Camada 1 (este ficheiro): regras determinísticas + aliases do catálogo. Cada documento leva a `citacao` (linha literal do
aviso) para revisão e auditoria. O que nenhum alias reconhece vai em `desconhecidos` -> fila de aliases na API.
"""
import html
import json
import re
from pathlib import Path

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


def montar_entrada(*, fonte_id, url, key, hash_, texto, titulo, cat, cfg=None, jp=None, publicado_ms=None, site_nome=None, host=None):
    """Monta a entrada de /api/pipeline/vagas e uma lista de avisos para a sonda. Nunca inventa: o que não se sabe fica por preencher
    e baixa a confiança (a API deixa em revisão)."""
    cfg = cfg or {}
    avisos = []
    titulo = html.unescape(titulo or '').strip()            # "&#8211;" nunca chega ao catálogo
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

    entrada = {'fonte_id': fonte_id, 'content_key': key, 'url': url, 'hash': hash_, 'confianca': conf, 'origem': 'regras',
               'desconhecidos': ex['desconhecidos'], 'vaga': vaga}
    return entrada, avisos
