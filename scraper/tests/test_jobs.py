import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from parsel import Selector

from scraper import classify_vagas, jobs_extract as jx
from scraper.adapters import get_adapter
from scraper.jobs_normalize import Catalogo, extrair_docs, montar_entrada
from scraper.tests import fixtures as fx


class R:
    def __init__(self, url, text):
        self.url, self.text, self.status, self.headers = url, text, 200, {}


CAT = Catalogo.carregar()
AT_URL = 'https://site.co.mz/2026/11/at-abre-concurso-650-vagas.html'


def at_html(prazo='30 dias de calendário'):
    return fx.pagina('Autoridade Tributária abre concurso para 650 vagas', fx.AT_BODY.replace('{PRAZO}', prazo))


def detalhe(url, html, cfg=None):
    return get_adapter('jobs', cfg or {}).parse_detail(R(url, html), None)


def test_hash_estavel_e_sensivel():
    a = jx.content_hash('Prazo: 15 de Dezembro  de 2026\nCV')
    assert a == jx.content_hash('prazo: 15 de dezembro de 2026 cv')          # espaços/maiúsculas não contam
    assert a != jx.content_hash('Prazo: 16 de Dezembro de 2026\nCV')          # um número conta


def test_corpo_ignora_barra_lateral_e_rodape():
    r = detalhe(AT_URL, at_html())
    assert r['vaga_ok'] and 'Popular Posts' not in r['texto'] and 'geral@site' not in r['texto']
    assert 'Registo criminal; - Carta de condução' not in r['texto']
    assert r['titulo'] == 'Autoridade Tributária abre concurso para 650 vagas'      # sem o sufixo "| Vagas MZ"
    assert '\n- Curriculum Vitae' in r['texto']                                      # listas preservadas


def test_aviso_AT_documentos_normalizados():
    r = detalhe(AT_URL, at_html())
    e, avisos = montar_entrada(fonte_id='src_x', url=AT_URL, key='k', hash_=r['hash'], texto=r['texto'], titulo=r['titulo'], cat=CAT, host='site.co.mz', site_nome='Vagas MZ')
    v = e['vaga']
    ids = [d['id'] for d in v['docs']]
    assert ids == ['requerimento', 'cv', 'bi', 'certificado', 'militar', 'atestado', 'nuit', 'honra', 'registo'], ids
    d = {x['id']: x for x in v['docs']}
    assert d['requerimento']['assinatura'] == 'reconhecida' and d['requerimento']['forma'] == 'gerado'
    assert d['bi']['forma'] == 'copia_autenticada' and d['bi']['alternativas'] == ['certidao_nascimento']
    assert d['honra']['forma'] == 'declaracao'
    assert e['desconhecidos'] == ['Declaração de bom comportamento cívico']
    assert v['tipo'] == 'concurso' and v['canal'] == 'email' and v['contacto'] == {'email': 'recrutamento@at.gov.mz'}
    assert v['entidade'] == 'Autoridade Tributária'
    assert v['prazoEm'] == '2026-12-16T21:59:59Z' and v['abreEm'] == '2026-11-15T22:00:00Z'
    assert all(x['citacao'] in r['texto'] for x in v['docs'] if 'citacao' in x), 'cada documento cita uma linha literal do aviso'
    assert d['registo']['quando'] == 'apos_aprovacao' and 'lista final' in d['registo']['citacao']   # dito em prosa, só aos aprovados


def test_privada_limpa_tem_confianca_para_publicar():
    html = fx.pagina('Empresa Exemplo Lda procura Assistente Administrativo', fx.PRIVADA_BODY)
    r = detalhe('https://site.co.mz/2026/11/assistente.html', html)
    e, avisos = montar_entrada(fonte_id='src_x', url='u', key='k', hash_=r['hash'], texto=r['texto'], titulo=r['titulo'], cat=CAT, host='site.co.mz')
    v = e['vaga']
    assert v['tipo'] == 'privada' and v['canal'] == 'email' and v['contacto']['email'] == 'rh@empresaexemplo.co.mz'
    assert [d['id'] for d in v['docs']] == ['cv', 'carta', 'bi', 'certificado']
    assert v['prazoEm'] == '2026-12-15T21:59:59Z' and v['provincia'] == 'Maputo'
    assert e['confianca'] >= 0.85 and not e['desconhecidos'], (e['confianca'], avisos)


def test_jsonld_jobposting_e_prazo_no_futuro():
    html = fx.pagina('Técnico de Vendas', '<p>Ver descrição.</p>', extra_head=fx.JSONLD_PRIVADA)
    r = detalhe('https://site.co.mz/2026/11/vendas.html', html)
    jp = r['jp']
    assert jp['title'] == 'Técnico de Vendas' and jp['entidade'] == 'Distribuidora Beira SA' and jp['local'] == 'Sofala'
    assert jp['valid_through'] and jp['valid_through'] > 1_700_000_000_000       # prazo no futuro NÃO é descartado
    assert jx.iso(jp['valid_through']) == '2026-12-20T21:59:59Z'
    assert r['vaga_ok'] and 'Curriculum Vitae' in r['texto'], 'sem corpo HTML, usa a descrição do JSON-LD'


def test_classificacao_nao_vaga():
    assert classify_vagas.url_verdict('https://s.co/2026/11/como-elaborar-um-cv-profissional.html')[0]
    assert classify_vagas.url_verdict('https://s.co/2026/11/lista-de-aprovados-concurso-x.html')[0]
    assert not classify_vagas.url_verdict('https://s.co/2026/11/at-abre-concurso-650-vagas.html')[0]
    assert classify_vagas.page_verdict('Texto sem nada a ver com emprego. ' * 20, 'Receita de bolo')[0]
    assert not classify_vagas.page_verdict(fx.PRIVADA_BODY, 'Assistente')[0]


def test_listagem_automatica_aceita_urls_do_blogger():
    posts = [(f'/2026/11/vaga-numero-{i}.html', f'Vaga número {i}') for i in range(5)]
    es = get_adapter('jobs', {}).list_entries(R('https://site.co.mz/', fx.listagem(posts)))
    assert len(es) == 5, [e.url for e in es]
    # o adaptador genérico (filmes) continua a não aceitar este formato: comportamento original preservado
    assert len(get_adapter('generic', {}).list_entries(R('https://site.co.mz/', fx.listagem(posts)))) == 0


def test_anexos_imagem():
    r = detalhe('https://site.co.mz/2026/11/aviso.html', fx.pagina('Aviso de concurso', fx.IMAGEM_BODY))
    assert not r['vaga_ok'] and r['anexos'] and r['anexos'][0]['tipo'] == 'imagem'


def test_documento_nao_listado_e_ligacao_requerimento_nao_cria_nuit():
    t = "Documentos a apresentar:\n- Requerimento com identificação, NUIT e contacto;\n- Curriculum Vitae"
    ids = [d['id'] for d in extrair_docs(t, CAT)['docs']]
    assert ids == ['requerimento', 'cv'], ids


MATOLA = """Documentos a apresentar na candidatura (em formato PDF):
- Requerimento dirigido ao Presidente do Conselho Municipal;
- Curriculum Vitae;
- Fotocópia da certidão de nascimento ou do BI;
- Fotocópia do certificado de habilitações literárias;
- Declaração de compromisso de honra;
- Declaração do bairro;
- NUIT;
- Senha de Imposto Pessoal Autárquico (IPA).
Após a selecção definitiva, o candidato apresenta o atestado de sanidade mental, a situação militar regularizada e a declaração de registo criminal."""


def test_matola_bairro_e_ipa_reconhecidos_e_documentos_so_apos_selecao():
    r = extrair_docs(MATOLA, CAT)
    d = {x['id']: x for x in r['docs']}
    assert r['desconhecidos'] == [], r['desconhecidos']
    assert {'bairro', 'ipa'} <= set(d), list(d)
    assert d['bairro']['quando'] == 'candidatura' and d['ipa']['quando'] == 'candidatura'
    for k in ('atestado', 'militar', 'registo'):
        assert d[k]['quando'] == 'apos_aprovacao', (k, d[k])
    assert [i for i, x in d.items() if x['quando'] == 'candidatura'] == ['requerimento', 'cv', 'certidao_nascimento', 'certificado', 'honra', 'bairro', 'nuit', 'ipa']


def test_ipa_nao_apanha_palavras_que_contem_ipa():
    ids = [x['id'] for x in extrair_docs("Documentos a apresentar:\n- Requerimento;\n- Participação em reunião;\n- Curriculum Vitae", CAT)['docs']]
    assert 'ipa' not in ids, ids


def test_canal_portal_com_as_formulacoes_reais_da_AT_e_da_Matola():
    from scraper.jobs_extract import canal_do_texto
    for txt in ("As candidaturas são submetidas através da página do Município da Matola, em https://cmcmatola.gov.mz/.",
                "A candidatura é feita exclusivamente por via electrónica, através do portal https://recrutamento.at.gov.mz, gerando comprovativo de submissão.",
                "As candidaturas devem ser submetidas por via electrónica na plataforma de recrutamento."):
        assert canal_do_texto(txt)['canal'] == 'portal', txt
    assert canal_do_texto("Enviar a candidatura por via electrónica para rh@entidade.co.mz")['canal'] == 'email'   # o email continua a ter prioridade
    assert canal_do_texto("Entregar os documentos na recepção.")['canal'] != 'portal'


def test_dados_completos_do_aviso_vao_para_o_site():
    """Descrição, requisitos e funções seguem na entrada: o site mostra a vaga inteira, sem mandar ninguém ao site de origem."""
    html = fx.pagina('Empresa Exemplo Lda procura Assistente Administrativo', fx.PRIVADA_BODY)
    r = detalhe('https://site.co.mz/2026/11/assistente.html', html)
    e, _ = montar_entrada(fonte_id='src_x', url='u', key='k', hash_=r['hash'], texto=r['texto'], titulo=r['titulo'], cat=CAT, host='site.co.mz')
    v = e['vaga']
    assert v['requisitos'] == ['12.ª classe ou equivalente', 'Experiência mínima de 1 ano'], v.get('requisitos')
    assert 'procura Assistente Administrativo' in v['descricao'] and 'Curriculum Vitae' in v['descricao'] and 'Popular Posts' not in v['descricao']
    assert 'funcoes' not in v                                            # o aviso não tem: não se inventa


def test_requisitos_ditos_em_prosa_e_funcoes_em_lista():
    from scraper.jobs_normalize import secoes_do_texto
    at = secoes_do_texto('O aviso estabelece os requisitos de admissão: 12.ª classe para Técnicos Tributários.\nDocumentos necessários\n- Curriculum Vitae')
    assert at['requisitos'] == ['12.ª classe para Técnicos Tributários'], at
    f = secoes_do_texto('Funções\n- Atender clientes\n- Arquivar documentos\nRequisitos\n- 12.ª classe\nComo se candidatar\nEnvie o CV')
    assert f['funcoes'] == ['Atender clientes', 'Arquivar documentos']      # pára no título seguinte
    assert f['requisitos'] == ['12.ª classe']
    assert secoes_do_texto('Sem nada de especial aqui.')['requisitos'] == []


def test_hash_inclui_a_versao_do_extractor():
    """Vagas já vistas só são reenviadas (com descrição/requisitos/funções) se o hash mudar quando o extractor evolui."""
    r = detalhe(AT_URL, at_html())
    sem_versao = jx.content_hash(f"{r['titulo']}\n{r['texto']}")
    assert jx.EXTRATOR_VERSAO and r['hash'] != sem_versao                   # a versão faz parte do hash
    assert r['hash'] == jx.content_hash(f"{jx.EXTRATOR_VERSAO}\n{r['titulo']}\n{r['texto']}")
    assert r['hash'] == detalhe(AT_URL, at_html())['hash']                   # e continua estável para o mesmo anúncio


# ── regressão: HTML cru nas vagas ────────────────────────────────────────────────────────────────────────────────────
import html as _h
import json as _json

from scraper.texto_limpo import limpar_linha, limpar_texto, tem_html

_SUJEIRA = ('<', '>', '&#', '&lt;', '&amp;', 'code-block', 'cais-social', 'ai-viewport', 'data-code', 'CONTENT END', '.cais', 'font-family', 'WhatsApp', 'Telegram', 'Receba novas vagas')


def _ld(desc):
    return '<script type="application/ld+json">' + _json.dumps({'@type': 'JobPosting', 'title': 'Supervisor de Limpeza', 'datePosted': '2026-11-20', 'validThrough': '2026-12-04',
                                                                'hiringOrganization': {'name': 'Imovisa'}, 'description': desc}) + '</script>'


def test_limpar_texto_cobre_html_literal_e_codificado():
    esperado = limpar_texto(fx.IMOVISA_HTML)
    for variante in (fx.IMOVISA_HTML, _h.escape(fx.IMOVISA_HTML, quote=False), _h.escape(_h.escape(fx.IMOVISA_HTML, quote=False), quote=False)):
        assert limpar_texto(variante) == esperado                       # literal, 1× e 2× codificado dão o mesmo texto
    for lixo in _SUJEIRA:
        assert lixo not in esperado, lixo
    assert '“ Você pode ser quem precisamos´´' in esperado and 'EPI’s' in esperado and '“Candidatar-me”' in esperado   # entidades viram caracteres
    assert '\n- Ensino secundário geral (12ª classe);\n- Alto sentido de responsabilidade;' in esperado                  # listas -> '- '
    assert limpar_texto(esperado) == esperado                           # idempotente
    assert not tem_html(esperado.replace('“', '').replace('”', '').replace('’', ''))


def test_limpar_texto_nao_estraga_texto_normal():
    t = 'Idade < 30 anos\n- Ensino secundário\nSalário: 15 000 MZN & subsídio <3'
    assert limpar_texto(t) == t
    assert limpar_linha('  Supervisor &#8211; Limpeza &amp; Higiene  ') == 'Supervisor – Limpeza & Higiene'
    assert limpar_linha('</h3>') == '' and limpar_linha('<ul>') == '' and limpar_linha('<li>Item;</li>') == 'Item;'


def test_jsonld_com_html_em_entidades_nao_vaza_para_o_texto():
    """O caso real: corpo HTML curto + JSON-LD cuja `description` traz o post inteiro com tags codificadas (&lt;div&gt;…)."""
    page = fx.pagina('Supervisor de Limpeza - Imovisa', '<p>Ver abaixo.</p>', extra_head=_ld(_h.escape(fx.IMOVISA_HTML, quote=False)))
    r = detalhe('https://site.co.mz/2026/11/supervisor-de-limpeza.html', page)
    assert r['vaga_ok']
    for lixo in _SUJEIRA:
        assert lixo not in r['texto'], lixo
    e, _ = montar_entrada(fonte_id='s', url='https://site.co.mz/2026/11/supervisor-de-limpeza.html', key='k', hash_=r['hash'], texto=r['texto'], titulo=r['titulo'], cat=CAT, jp=r['jp'])
    v = e['vaga']
    assert v['requisitos'] == ['Ensino secundário geral (12ª classe);'.rstrip(';'), 'Alto sentido de responsabilidade', 'Conhecimentos de trabalhos em altura (com certificação será preferencial)']
    assert len(v['funcoes']) == 2 and v['funcoes'][1].endswith('EPI’s apropriados')
    for campo in ('descricao', 'titulo', 'entidade', 'notas'):
        assert not tem_html((v.get(campo) or '').replace('“', '').replace('”', '').replace('’', '')), campo
    for lista in (v['requisitos'], v['funcoes']):
        assert all(len(x) >= 3 and '<' not in x for x in lista)
    assert all('<' not in (d.get('citacao') or '') for d in v['docs'])


def test_corpo_html_ignora_blocos_de_anuncio_e_banners():
    page = fx.pagina('Supervisor de Limpeza - Imovisa', fx.IMOVISA_HTML)
    r = detalhe('https://site.co.mz/2026/11/supervisor-de-limpeza.html', page)
    for lixo in _SUJEIRA:
        assert lixo not in r['texto'], lixo
    assert 'Supervisionar as actividades de limpeza' in r['texto'] and '\n- Alto sentido de responsabilidade;' in r['texto']


def test_mesmo_texto_venha_do_jsonld_ou_do_corpo():
    a = detalhe('https://site.co.mz/2026/11/x.html', fx.pagina('Supervisor de Limpeza - Imovisa', '<p>Ver abaixo.</p>', extra_head=_ld(_h.escape(fx.IMOVISA_HTML, quote=False))))
    b = detalhe('https://site.co.mz/2026/11/x.html', fx.pagina('Supervisor de Limpeza - Imovisa', fx.IMOVISA_HTML))
    assert limpar_texto(a['texto']) == limpar_texto(b['texto'])      # mesmo conteúdo útil, venha do JSON-LD ou do corpo
