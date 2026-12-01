"""HTML de exemplo (estilo Blogger/WordPress, com barra lateral "Popular Posts" para testar a zona do conteúdo)."""

SIDEBAR = """<aside class="sidebar widget"><h3>Popular Posts</h3><ul>
<li><a href="/2026/10/outra-vaga-antiga.html">Outra vaga antiga</a> Documentos a apresentar: - Registo criminal; - Carta de condução</li></ul></aside>
<footer>Contactos: geral@site.co.mz</footer>"""

AT_BODY = """<p>O despacho de 29 de Outubro de 2026 abre concurso público de ingresso para 650 vagas na Autoridade Tributária de Moçambique.</p>
<p>O aviso de abertura do concurso público estabelece os requisitos de admissão: 12.ª classe para Técnicos Tributários e 10.ª classe para Auxiliares Tributários.</p>
<h2>Documentos necessários</h2>
<ul>
<li>Requerimento dirigido ao Presidente da Autoridade Tributária, contendo identificação, NUIT, categoria, província e contacto, com assinatura reconhecida por notário;</li>
<li>Curriculum Vitae;</li>
<li>Fotocópia autenticada do BI ou da certidão de registo de nascimento;</li>
<li>Fotocópia autenticada do certificado de habilitações;</li>
<li>Comprovativo da situação militar;</li>
<li>Atestado de aptidão física;</li>
<li>NUIT;</li>
<li>Declaração sob compromisso de honra de não se encontrar aposentado;</li>
<li>Declaração de bom comportamento cívico;</li>
</ul>
<h2>Como submeter</h2>
<p>A candidatura é exclusivamente electrónica, enviada para recrutamento@at.gov.mz. O prazo é de {PRAZO} a contar de 16 de Novembro de 2026.</p>
<p>O certificado de registo criminal só é exigido depois da publicação da lista final dos aprovados.</p>"""

PRIVADA_BODY = """<p>A Empresa Exemplo Lda, sediada em Maputo, procura Assistente Administrativo para reforçar a sua equipa.</p>
<h2>Requisitos</h2><ul><li>12.ª classe ou equivalente</li><li>Experiência mínima de 1 ano</li></ul>
<h2>Documentos a apresentar</h2>
<ul><li>Curriculum Vitae actualizado</li><li>Carta de apresentação</li><li>Cópia do BI</li><li>Cópia do certificado de habilitações</li></ul>
<p>Envie o seu CV para rh@empresaexemplo.co.mz até 15 de Dezembro de 2026. Apenas serão contactados os candidatos pré-seleccionados.</p>"""

JSONLD_PRIVADA = """<script type="application/ld+json">{"@context":"https://schema.org","@type":"JobPosting","title":"Técnico de Vendas","datePosted":"2026-11-20",
"validThrough":"2026-12-20T23:59:59+02:00","hiringOrganization":{"@type":"Organization","name":"Distribuidora Beira SA"},
"jobLocation":{"@type":"Place","address":{"addressRegion":"Sofala","addressLocality":"Beira"}},"description":"<p>Procuramos técnico de vendas.</p><ul><li>Curriculum Vitae</li><li>Cópia do BI</li></ul><p>Enviar candidatura para vendas@distribeira.co.mz</p> mais texto de preenchimento para ultrapassar o mínimo de caracteres do corpo do anúncio, descrevendo funções, responsabilidades, requisitos de experiência e horário de trabalho do cargo."}</script>"""

TUTORIAL_BODY = "<p>Neste artigo ensinamos como elaborar um CV profissional passo a passo, com dicas e modelos. " + "Texto de exemplo. " * 30 + "</p>"

IMAGEM_BODY = '<p>Aviso em anexo.</p><img src="/img/aviso-concurso.jpg" alt="aviso">'


def pagina(titulo, corpo, extra_head="", classe="post-body"):
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{titulo} | Vagas MZ</title>
<meta property="og:site_name" content="Vagas MZ"><meta property="og:title" content="{titulo}">{extra_head}</head>
<body><header><nav><a href="/">Início</a></nav></header>
<div class="post-outer"><h1 class="post-title entry-title">{titulo}</h1><div class="{classe}">{corpo}</div></div>{SIDEBAR}</body></html>"""


def listagem(posts, older=None):
    cards = "".join(f'<article class="post"><h2 class="post-title"><a href="{u}">{t}</a></h2></article>' for u, t in posts)
    nxt = f'<a class="blog-pager-older-link" href="{older}">Mais antigos</a>' if older else ""
    return f'<!doctype html><html><head><meta charset="utf-8"><title>Vagas MZ</title></head><body><nav><a href="/sobre">Sobre</a></nav><main>{cards}</main>{nxt}</body></html>'


# ── regressão «HTML cru nas vagas» (aviso real da Imovisa, via JSON-LD com o HTML codificado em entidades) ─────────────────
BANNER_ANUNCIO = """<div class='code-block code-block-8' style='margin: 8px auto; text-align: center; display: block; clear: both;'>
<style>
.cais-social-banner { font-family: inherit; background: #ffffff; border-left: 4px solid #ff6b00; }
.cais-social-btn { color: #ffffff !important; }
</style>
<div class="cais-social-banner"><div class="cais-social-text">Receba novas vagas <strong>grátis e em tempo real</strong></div>
<div class="cais-social-actions"><a href="https://whatsapp.com/channel/x" class="cais-social-btn" target="_blank"><svg viewBox="0 0 24 24"><path d="M17.472 14.382"/></svg>WhatsApp</a>
<a href="https://t.me/sovagasmz" class="cais-social-btn">Telegram</a></div></div></div>"""

IMOVISA_ARTIGO = """<article>
<h2>IMOVISA IMOBILIÁRIA DE MOÇAMBIQUE, SA</h2>
<h3>CANDIDATURA EXTERNA</h3>
<p><strong>Aviso nº 35/RH/2027</strong></p>
<p><em>&#8220; Você pode ser quem precisamos´´</em></p><div class='code-block code-block-6 ai-viewport-2 ai-viewport-3' style='margin: 8px auto;'>
</div>
<h3>Assunto: Supervisor de Limpeza</h3>
<p>Informamos que entre os dias 23 de Novembro a 05 de Dezembro de 2026 decorrerá o recrutamento para vaga de Supervisor de Limpeza.</p><div class='ai-viewports ai-viewport-2 ai-insert-13-86269037' data-insertion-position='prepend' data-code='PGRpdiBjbGFzcz0nY29kZS1ibG9jayBjb2RlLWJsb2NrLTEzJz4=' data-block='13'></div>
<h3>Missão da função</h3>
<p>Supervisionar as actividades de limpeza e higienização.</p>
<h3>Requisitos Comuns:</h3>
<ul>
<li>Ensino secundário geral (12ª classe);</li>
<li>Alto sentido de responsabilidade;</li>
<li>Conhecimentos de trabalhos em altura (com certificação será preferencial);</li>
</ul>
<h3>Responsabilidades:</h3>
<ul>
<li>Realizar reuniões diárias e semanais de sensibilização e coordenação de actividades com as equipas;</li>
<li>Garantir a segurança e higiene no trabalho, assegurando que todos utilizem os EPI&#8217;s apropriados;</li>
</ul>
<h3>Candidatura</h3>
<p>A candidatura deverá ser enviada para o e-mail indicado no botão &#8220;Candidatar-me&#8221; abaixo.</p>
<p><strong>Periodo de candidatura:</strong> 23 de Novembro a 04 de Dezembro de 2026</p>
<p>Com os melhores cumprimentos,</p>
<p><strong>A Direcção de Recursos Humanos</strong></p>
</article>
<!-- CONTENT END 2 -->"""

IMOVISA_HTML = BANNER_ANUNCIO + "\n" + IMOVISA_ARTIGO
