"""Classificação para vagas: o que NÃO é um anúncio (tutoriais, institucionais, resultados, agregadores). Conservador como o
classify.py original: na dúvida é anúncio — esconder uma vaga custa mais do que mostrar uma página a mais (que a revisão apanha)."""
import re

from .classify import url_slug
from .jobs_extract import norm

_URL_NAO_VAGA = [
    (r'^(sobre|about|contacto|contato|contact|fale-conosco|anuncie|publicidade|cookies|faq)(-|$)', 'página institucional'),
    (r'(^|-)(politica|termos|privacidade|privacy|dmca)(-|$)', 'política/termos'),
    (r'(^|-)(como-(elaborar|fazer|escrever|preparar|montar|criar)|dicas?|modelo-de-(cv|carta|curriculo)|exemplos?-de-(cv|carta))(-|$)', 'tutorial/dicas'),
    (r'(^|-)(lista-de-(admitidos|aprovados|classificados|candidatos)|resultados?-d[eo]|convocatoria|convocados?|pauta)(-|$)', 'resultado/convocatória (não é vaga)'),
    (r'^(vagas|empregos?|ofertas?)-(em|por|de|para)-[a-z-]+$', 'listagem por local/área (não é anúncio)'),
    (r'^(todas-as-)?(vagas|empregos|ofertas)$|^(empregadores|empresas|candidaturas|candidatos|gestao|painel|enviar|suporte|artigos)$', 'área do site (não é anúncio)'),
    (r'(^|-)(bolsas?-de-estudo?|vagas-da-semana|vagas-abertas|ofertas-de-emprego-d[ae])(-|$)', 'bolsa/agregador'),
]
_TITULO_NAO_VAGA = re.compile(r'\b(como (elaborar|fazer|escrever|preparar)|dicas? (para|de)|exemplos? de (cv|carta)|vagas (da|de|desta) semana|melhores vagas|lista de (admitidos|aprovados|classificados))\b')


def url_verdict(url, title=None):
    slug = url_slug(url)
    slug = re.sub(r'\.html?$', '', slug)
    for rx, why in _URL_NAO_VAGA:
        if re.search(rx, slug):
            return True, why
    if title and _TITULO_NAO_VAGA.search(norm(title)):
        return True, 'tutorial/agregador (título)'
    return False, None


def split_entries(entries):
    kept, dropped = [], []
    for e in entries:
        bad, why = url_verdict(e.url, e.title)
        (dropped.append((e, why)) if bad else kept.append(e))
    return kept, dropped


_SINAIS = [r'\bvagas?\b', r'candidatur', r'requisitos?', r'recrutamento', r'\bconcurso\b', r'contrata', r'admite', r'\bcv\b|curriculum', r'habilitac', r'perfil', r'funcoes|responsabilidades', r'prazo']


def page_verdict(texto, titulo):
    """(não_é_vaga, motivo) — só com evidência positiva."""
    n = norm(f'{titulo}\n{texto}')
    if _TITULO_NAO_VAGA.search(norm(titulo or '')):
        return True, 'tutorial/agregador'
    sinais = sum(1 for p in _SINAIS if re.search(p, n))
    if sinais == 0:
        return True, 'sem sinais de vaga (nenhum de: vaga, candidatura, requisitos, prazo…)'
    return False, None
