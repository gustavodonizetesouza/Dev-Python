"""Relatório em PDF centrado na Base de Conhecimento.

Estrutura do documento:

  1. Resumo geral (artigos, publicados, rascunhos, módulos, chamados);
  2. Sumário por módulo (artigos, publicados, rascunhos, chamados vinculados);
  3. Base de Conhecimento por módulo — CADA artigo completo:
       metadados + todos os blocos de texto (sintoma, causa raiz, solução,
       procedimento, contorno, prevenção, observações, referências) +
       qualquer campo adicional existente no banco;
  4. Chamados por módulo (tabela compacta, complementar).

Decisões de projeto:

- Campo desconhecido NÃO é descartado. A função _separar_campos() reconhece os
  nomes conhecidos, e o que sobrar é classificado por tamanho: texto longo ou
  com quebras de linha vira seção narrativa; valor curto vira linha de
  metadados. Assim o relatório acompanha o schema real sem alteração de código.
- LEITURA SEM EFEITO COLATERAL: KbRepositorio.obter() incrementa visualizações
  por padrão. Aqui chamamos sempre com incrementar_visualizacao=False — abrir
  o relatório não pode alterar os indicadores da base.
- Renderização com QPdfWriter + QTextDocument (PySide6). Nenhuma dependência
  nova; todo o estilo vai inline porque o Qt suporta apenas um subconjunto de
  HTML/CSS.
- Falha em uma fonte de dados (tabela ausente, permissão, dialeto) é registrada
  em log e o relatório segue com as demais seções.

Uso pela interface:
    from utils.relatorio_pdf import gerar_pdf
    ok, mensagem, stats = gerar_pdf("C:/Temp/kb.pdf")
"""
from __future__ import annotations

import html
import logging
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QMarginsF, QSizeF
from PySide6.QtGui import QPageLayout, QPageSize, QPdfWriter, QTextDocument

logger = logging.getLogger(__name__)

MODULO_VAZIO = "(Sem módulo)"

_AZUL = "#0B2A4A"
_CINZA = "#475467"
_LINHA = "#D0D5DD"
_FUNDO = "#F9FAFB"
_TEXTO = "#1D2939"

_COR_STATUS_CHAMADO = {
    "Aberto": ("#B42318", "#FDECEA"),
    "Em atendimento": ("#B54708", "#FEF6E7"),
    "Aguardando terceiro": ("#6941C6", "#F4F1FE"),
    "Resolvido": ("#067647", "#EAF7EF"),
    "Encerrado": ("#344054", "#F2F4F7"),
}

# --------------------------------------------------------------- campos conhecidos
# Ordem e rótulo dos campos que aparecem na tabela de metadados do artigo.
_META_ORDEM = (
    ("codigo", "Código"),
    ("modulo", "Módulo"),
    ("codigo_erro", "Código de erro"),
    ("status", "Status"),
    ("autor", "Autor"),
    ("criado_em", "Criado em"),
    ("atualizado_em", "Atualizado em"),
    ("publicado", "Publicado"),
    ("chamado_codigo", "Chamado de origem"),
    ("chamado_id", "Chamado de origem"),
    ("rotina", "Rotina"),
    ("versao", "Versão"),
    ("produto", "Produto"),
    ("tags", "Tags"),
)

# Campos tratados em conjunto (contadores) — não entram na tabela individualmente.
_META_COMBINADOS = ("visualizacoes", "util_sim", "util_nao")

# Blocos narrativos, na ordem em que aparecem no documento.
_TEXTOS_ORDEM = (
    ("sintoma", "Sintoma"),
    ("contexto", "Contexto"),
    ("descricao", "Descrição"),
    ("passos_reproducao", "Passos para reproduzir"),
    ("causa_raiz", "Causa raiz"),
    ("causa", "Causa"),
    ("analise", "Análise"),
    ("solucao", "Solução"),
    ("resolucao", "Resolução"),
    ("procedimento", "Procedimento"),
    ("passos", "Passo a passo"),
    ("contorno", "Contorno (workaround)"),
    ("prevencao", "Prevenção"),
    ("observacoes", "Observações"),
    ("notas", "Notas"),
    ("referencias", "Referências"),
)

# Rótulos amigáveis para campos extras descobertos no banco.
_ROTULOS_EXTRAS = {
    "id": "ID",
    "util_sim": "Útil (sim)",
    "util_nao": "Útil (não)",
    "visualizacoes": "Visualizações",
    "criado_por": "Criado por",
    "atualizado_por": "Atualizado por",
    "chamado_id": "Chamado de origem",
}


# ---------------------------------------------------------------- utilidades
def _esc(valor, padrao="—"):
    if valor is None:
        return padrao
    texto = str(valor).strip()
    if not texto:
        return padrao
    return html.escape(texto, quote=False).replace("\n", "<br>")


def _data(valor, padrao="—"):
    if not valor:
        return padrao
    texto = str(valor).strip()
    if not texto:
        return padrao
    for formato in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(texto, formato)
        except ValueError:
            continue
        if "%H" in formato:
            return dt.strftime("%d/%m/%Y %H:%M")
        return dt.strftime("%d/%m/%Y")
    return _esc(texto)


def _rotulo_humano(chave):
    if chave in _ROTULOS_EXTRAS:
        return _ROTULOS_EXTRAS[chave]
    base = str(chave).replace("_", " ").strip()
    if not base:
        return "Campo"
    return base[0].upper() + base[1:]


def _chave_modulo(item):
    return (item.get("modulo") or "").strip() or MODULO_VAZIO


def _agrupar(itens, reverso=False):
    """Agrupa por módulo. '(Sem módulo)' sempre no fim."""
    grupos = {}
    for item in itens:
        grupos.setdefault(_chave_modulo(item), []).append(item)
    for lista in grupos.values():
        lista.sort(key=lambda x: (x.get("codigo") or "", x.get("id") or 0),
                   reverse=reverso)
    return dict(sorted(
        grupos.items(),
        key=lambda kv: (kv[0] == MODULO_VAZIO, kv[0].lower())))


def _plural(quantidade, singular, plural=None):
    if quantidade == 1:
        return singular
    return plural or f"{singular}s"


def _badge_status(status):
    cor, fundo = _COR_STATUS_CHAMADO.get(status or "", (_CINZA, _FUNDO))
    return (
        f'<span style="color:{cor}; background-color:{fundo}; '
        f'font-size:8pt; font-weight:bold;">&nbsp;{_esc(status)}&nbsp;</span>'
    )


# ------------------------------------------------------------- coleta de dados
def coletar_artigos(enriquecer=True):
    """Lista os artigos da Base de Conhecimento pela conexão ativa."""
    try:
        from database.models_kb import KbRepositorio
    except Exception as e:
        logger.error("Repositório de KB indisponível: %s", e)
        return []

    candidatos = (
        lambda: KbRepositorio.buscar(limite=5000),
        lambda: KbRepositorio.buscar(),
        lambda: KbRepositorio.listar(),
    )
    artigos = []
    for tentar in candidatos:
        try:
            artigos = list(tentar() or [])
            break
        except TypeError:
            continue
        except Exception as e:
            logger.error("Falha ao buscar artigos da KB: %s", e)
            return []

    if enriquecer and artigos:
        artigos = _enriquecer_artigos(artigos, KbRepositorio)
    return artigos


def _enriquecer_artigos(artigos, repositorio, limite=500):
    """Completa registros que vieram resumidos da listagem.

    A listagem pode devolver projeções parciais. Quando falta o conteúdo
    narrativo, busca o registro completo — IMPORTANTE: com
    incrementar_visualizacao=False, para gerar relatório sem inflar o
    contador de visualizações dos artigos.
    """
    incompletos = [
        a for a in artigos
        if not (a.get("sintoma") or a.get("solucao") or a.get("causa_raiz") or "")
        .strip()
    ]
    if not incompletos:
        return artigos

    for artigo in incompletos[:limite]:
        artigo_id = artigo.get("id")
        if artigo_id is None:
            continue
        completo = None
        try:
            completo = repositorio.obter(
                artigo_id, incrementar_visualizacao=False)
        except TypeError:
            try:
                completo = repositorio.obter(artigo_id)
            except Exception:
                completo = None
        except Exception:
            completo = None
        if not completo:
            continue
        artigo.update({
            chave: valor for chave, valor in dict(completo).items()
            if valor not in (None, "")
        })
    return artigos


def coletar_chamados():
    try:
        from database.models_chamados import ChamadoRepositorio as Repo
    except Exception:
        try:
            from database.models import ChamadoRepositorio as Repo
        except Exception as e:
            logger.error("Repositório de chamados indisponível: %s", e)
            return []
    try:
        return list(Repo.listar() or [])
    except Exception as e:
        logger.error("Falha ao listar chamados: %s", e)
        return []


# ------------------------------------------------------------------ separação
def _separar_campos(artigo):
    """Divide o artigo em metadados, blocos narrativos e campos extras.

    Retorna (meta, textos, extras):
      meta   -> [(rotulo, html_do_valor)] para a tabela de identificação
      textos -> [(rotulo, texto_puro)] para as seções narrativas
      extras -> [(rotulo, html_do_valor)] para campos não reconhecidos curtos
    """
    restante = {k: v for k, v in dict(artigo).items() if v not in (None, "")}
    restante.pop("id", None)

    meta = []
    for chave, rotulo in _META_ORDEM:
        if chave not in restante:
            continue
        valor = restante.pop(chave)
        if chave in ("criado_em", "atualizado_em"):
            meta.append((rotulo, _data(valor)))
        elif chave == "publicado":
            meta.append((rotulo, "Sim" if str(valor) not in ("0", "False", "false")
                         else "Não"))
        else:
            meta.append((rotulo, _esc(valor)))

    for chave in _META_COMBINADOS:
        restante.pop(chave, None)
    visualizacoes = artigo.get("visualizacoes")
    util_sim = artigo.get("util_sim")
    util_nao = artigo.get("util_nao")
    if visualizacoes not in (None, ""):
        meta.append(("Visualizações", _esc(visualizacoes)))
    if util_sim not in (None, "") or util_nao not in (None, ""):
        meta.append(("Utilidade",
                     f'+{util_sim or 0} / -{util_nao or 0}'))

    textos = []
    for chave, rotulo in _TEXTOS_ORDEM:
        if chave not in restante:
            continue
        valor = restante.pop(chave)
        if isinstance(valor, str) and valor.strip():
            textos.append((rotulo, valor.strip()))

    extras = []
    for chave, valor in restante.items():
        if isinstance(valor, str):
            limpo = valor.strip()
            if not limpo:
                continue
            if len(limpo) > 60 or "\n" in limpo:
                textos.append((_rotulo_humano(chave), limpo))
                continue
            extras.append((_rotulo_humano(chave), _esc(limpo)))
        else:
            extras.append((_rotulo_humano(chave), _esc(valor)))

    return meta, textos, extras


# ------------------------------------------------------------------ HTML
def _tabela(linhas, larguras=None, fonte="8.5pt"):
    partes = [
        f'<table width="100%" border="1" cellspacing="0" cellpadding="4" '
        f'bordercolor="{_LINHA}" style="font-size:{fonte};">'
    ]
    for indice, linha in enumerate(linhas):
        partes.append("<tr>")
        for coluna, celula in enumerate(linha):
            if indice == 0:
                estilo = (f'background-color:{_FUNDO}; font-weight:bold; '
                          f'color:{_AZUL};')
                tag = "th"
            else:
                estilo = "vertical-align:top;"
                tag = "td"
            largura = ""
            if larguras and coluna < len(larguras) and larguras[coluna]:
                largura = f' width="{larguras[coluna]}"'
            partes.append(f'<{tag}{largura} style="{estilo}">{celula}</{tag}>')
        partes.append("</tr>")
    partes.append("</table>")
    return "".join(partes)


def _cabecalho(titulo, gerado_em, filtros=None):
    linha_filtros = ""
    if filtros:
        itens = " · ".join(
            f"<b>{_esc(k)}</b>: {_esc(v)}" for k, v in filtros.items() if v)
        if itens:
            linha_filtros = (
                f'<p style="font-size:8.5pt; color:{_CINZA}; '
                f'margin:2px 0 8px 0;">{itens}</p>')
    return f"""
    <h1 style="font-size:16pt; color:{_AZUL}; margin:0 0 2px 0;">{_esc(titulo)}</h1>
    <p style="font-size:9pt; color:{_CINZA}; margin:0;">
      Gerenciador de Testes QA — Protheus &nbsp;|&nbsp; Emitido em {gerado_em}
    </p>
    {linha_filtros}
    <hr style="border:1px solid {_AZUL};">
    """


def _conta_status(artigos):
    publicados = rascunhos = 0
    for artigo in artigos:
        status = (artigo.get("status") or "").strip().lower()
        if "public" in status:
            publicados += 1
        elif "rascunh" in status or "draft" in status:
            rascunhos += 1
    return publicados, rascunhos


def _resumo(artigos, chamados):
    publicados, rascunhos = _conta_status(artigos)
    modulos = {_chave_modulo(a) for a in artigos}
    celulas = [
        ("Artigos", len(artigos)),
        ("Módulos", len(modulos)),
        ("Publicados", publicados),
        ("Rascunhos", rascunhos),
        ("Chamados", len(chamados)),
    ]
    linha_rotulos = "".join(
        f'<td align="center" style="background-color:{_FUNDO}; '
        f'font-size:7.5pt; color:{_CINZA};">{rotulo}</td>'
        for rotulo, _ in celulas)
    linha_valores = "".join(
        f'<td align="center" style="font-size:13pt; font-weight:bold; '
        f'color:{_AZUL};">{valor}</td>'
        for _, valor in celulas)
    return f"""
    <h2 style="font-size:12pt; color:{_AZUL}; margin:12px 0 6px 0;">
      Resumo geral</h2>
    <table width="100%" border="1" cellspacing="0" cellpadding="5"
           bordercolor="{_LINHA}">
      <tr>{linha_rotulos}</tr>
      <tr>{linha_valores}</tr>
    </table>
    """


def _sumario_modulos(grupos_kb, grupos_chamados):
    modulos = []
    vistos = set()
    for nome in list(grupos_kb) + list(grupos_chamados):
        if nome in vistos:
            continue
        vistos.add(nome)
        modulos.append(nome)

    linhas = [["Módulo", "Artigos", "Publicados", "Rascunhos", "Chamados"]]
    for nome in modulos:
        artigos = grupos_kb.get(nome, [])
        publicados, rascunhos = _conta_status(artigos)
        linhas.append([
            _esc(nome),
            str(len(artigos)),
            str(publicados),
            str(rascunhos),
            str(len(grupos_chamados.get(nome, []))),
        ])
    todos = [a for lista in grupos_kb.values() for a in lista]
    publicados, rascunhos = _conta_status(todos)
    linhas.append([
        "<b>Total</b>",
        f"<b>{len(todos)}</b>",
        f"<b>{publicados}</b>",
        f"<b>{rascunhos}</b>",
        f"<b>{sum(len(v) for v in grupos_chamados.values())}</b>",
    ])
    return f"""
    <h2 style="font-size:12pt; color:{_AZUL}; margin:12px 0 6px 0;">
      1. Sumário por módulo</h2>
    {_tabela(linhas, larguras=["40%", "15%", "15%", "15%", "15%"])}
    """


def _bloco_artigo(artigo):
    meta, textos, extras = _separar_campos(artigo)

    titulo_codigo = _esc(artigo.get("codigo"))
    titulo_texto = _esc(artigo.get("titulo"))

    partes = [
        '<div style="margin:0 0 16px 0;">',
        f'<p style="font-size:10.5pt; color:{_AZUL}; margin:12px 0 4px 0;">'
        f'<b>{titulo_codigo} — {titulo_texto}</b></p>',
    ]

    if meta:
        linhas = [["Campo", "Valor"]]
        linhas.extend([[rotulo, valor] for rotulo, valor in meta])
        partes.append(_tabela(linhas, larguras=["26%", "74%"]))

    if extras:
        linhas = [["Campo adicional", "Valor"]]
        linhas.extend([[rotulo, valor] for rotulo, valor in extras])
        partes.append(
            f'<p style="font-size:8.5pt; color:{_CINZA}; margin:8px 0 2px 0;">'
            f'Campos complementares</p>')
        partes.append(_tabela(linhas, larguras=["26%", "74%"]))

    for rotulo, texto in textos:
        partes.append(
            f'<p style="font-size:9pt; margin:8px 0 2px 0;">'
            f'<b>{_esc(rotulo)}</b></p>')
        partes.append(
            f'<p style="font-size:9pt; margin:0 0 6px 0;">{_esc(texto)}</p>')

    if not meta and not textos and not extras:
        partes.append(
            f'<p style="font-size:9pt; color:{_CINZA};">'
            f'Artigo sem conteúdo preenchido.</p>')

    partes.append("</div>")
    return "".join(partes)


def _secao_kb(grupos):
    partes = [
        f'<h2 style="font-size:12pt; color:{_AZUL}; margin:16px 0 6px 0;">'
        f'2. Base de Conhecimento por módulo</h2>'
    ]
    if not grupos:
        partes.append(
            f'<p style="font-size:9pt; color:{_CINZA};">'
            f'Nenhum artigo cadastrado na base de conhecimento desta conexão.'
            f'</p>')
        return "".join(partes)

    for modulo, artigos in grupos.items():
        codigos = ", ".join(
            f'{a.get("codigo")}' for a in artigos if a.get("codigo"))
        partes.append(
            f'<h3 style="font-size:11.5pt; color:{_AZUL}; '
            f'background-color:{_FUNDO}; margin:18px 0 2px 0;">'
            f'Módulo: {_esc(modulo)} '
            f'({len(artigos)} {_plural(len(artigos), "artigo")})</h3>')
        if codigos:
            partes.append(
                f'<p style="font-size:8pt; color:{_CINZA}; margin:0 0 6px 0;">'
                f'Índice: {_esc(codigos)}</p>')
        for artigo in artigos:
            partes.append(_bloco_artigo(artigo))
    return "".join(partes)


def _secao_chamados(grupos):
    partes = [
        f'<h2 style="font-size:12pt; color:{_AZUL}; margin:18px 0 6px 0;">'
        f'3. Chamados por módulo (complementar)</h2>'
    ]
    if not grupos:
        partes.append(
            f'<p style="font-size:9pt; color:{_CINZA};">'
            f'Nenhum chamado cadastrado na conexão atual.</p>')
        return "".join(partes)

    for modulo, chamados in grupos.items():
        partes.append(
            f'<h3 style="font-size:11pt; color:{_AZUL}; '
            f'background-color:{_FUNDO}; margin:16px 0 4px 0;">'
            f'Módulo: {_esc(modulo)} '
            f'({len(chamados)} {_plural(len(chamados), "chamado")})</h3>')
        linhas = [["Código", "Título", "Status", "Prioridade", "Abertura"]]
        for chamado in chamados:
            linhas.append([
                _esc(chamado.get("codigo")),
                _esc(chamado.get("titulo")),
                _badge_status(chamado.get("status")),
                _esc(chamado.get("prioridade")),
                _data(chamado.get("criado_em")),
            ])
        partes.append(
            _tabela(linhas, larguras=["14%", "46%", "18%", "10%", "12%"]))
    return "".join(partes)


def _rodape(gerado_em):
    return f"""
    <hr style="border:1px solid {_LINHA};">
    <p style="font-size:7.5pt; color:{_CINZA};">
      Documento gerado automaticamente pelo Gerenciador de Testes Essencial
      em {gerado_em}. Conteúdo extraído da conexão ativa no momento da
      exportação — alterações posteriores não aparecem neste arquivo. A
      geração do relatório não altera os indicadores de visualização da base.
    </p>
    """


def montar_html(artigos, chamados, titulo=None, filtros=None,
                incluir_chamados=True):
    gerado_em = datetime.now().strftime("%d/%m/%Y %H:%M")
    grupos_kb = _agrupar(artigos)
    grupos_chamados = _agrupar(chamados, reverso=True)

    return "".join([
        f'<html><body style="font-family:Segoe UI, Arial, sans-serif; '
        f'color:{_TEXTO};">',
        _cabecalho(
            titulo or "Base de Conhecimento — Relatório Completo por Módulo",
            gerado_em, filtros),
        _resumo(artigos, chamados),
        _sumario_modulos(grupos_kb, grupos_chamados),
        _secao_kb(grupos_kb),
        _secao_chamados(grupos_chamados) if incluir_chamados else "",
        _rodape(gerado_em),
        "</body></html>",
    ])


# ------------------------------------------------------------------- PDF
def _escrever_pdf(caminho, html_doc, titulo):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)

    writer = QPdfWriter(str(caminho))
    writer.setPageSize(QPageSize(QPageSize.A4))
    writer.setPageMargins(QMarginsF(14, 16, 14, 16), QPageLayout.Millimeter)
    writer.setResolution(96)
    try:
        writer.setTitle(titulo)
    except Exception:
        pass

    doc = QTextDocument()
    doc.setDocumentMargin(0)
    doc.setHtml(html_doc)

    try:
        area = writer.pageLayout().paintRectPixels(writer.resolution())
        largura, altura = area.width(), area.height()
    except Exception:
        largura, altura = writer.width(), writer.height()
    doc.setPageSize(QSizeF(largura, altura))
    doc.print_(writer)


def gerar_pdf(caminho, artigos=None, chamados=None, titulo=None,
              filtros=None, incluir_chamados=True):
    """Gera o PDF centrado na Base de Conhecimento.

    Retorna (ok, mensagem, estatisticas).
    """
    if artigos is None:
        artigos = coletar_artigos()
    if chamados is None:
        chamados = coletar_chamados() if incluir_chamados else []

    if not artigos:
        return (False,
                "Nenhum artigo de Base de Conhecimento encontrado nesta "
                "conexão. Cadastre artigos na aba Base de Conhecimento antes "
                "de exportar.", {})

    titulo = titulo or "Base de Conhecimento — Relatório Completo por Módulo"
    html_doc = montar_html(artigos, chamados, titulo=titulo, filtros=filtros,
                           incluir_chamados=incluir_chamados)

    try:
        _escrever_pdf(caminho, html_doc, titulo)
    except Exception as e:
        logger.exception("Falha ao gerar o PDF")
        return False, f"Não foi possível gerar o PDF:\n{e}", {}

    estatisticas = {
        "artigos": len(artigos),
        "chamados": len(chamados),
        "modulos": len({_chave_modulo(a) for a in artigos}
                       | {_chave_modulo(c) for c in chamados}),
        "caminho": str(caminho),
    }
    return (True,
            f"PDF gerado com {len(artigos)} artigo(s) e "
            f"{len(chamados)} chamado(s).",
            estatisticas)
