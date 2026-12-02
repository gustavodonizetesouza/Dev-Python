"""Leitura e normalização de XMLs de NF-e, NFC-e e eventos.

Suporta layouts:
  - nfeProc (NF-e/NFC-e processada, com protocolo)
  - NFe (sem protocolo de autorização)
  - procEventoNFe / evento / envEvento (cancelamento e CC-e)

Não suporta NFS-e (layout ABRASF/prefeitura) nem CT-e.
"""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

STATUS_PROTOCOLO = {
    "100": "Autorizada",
    "150": "Autorizada",
    "101": "Cancelada",
    "135": "Cancelada",
    "155": "Cancelada",
    "110": "Denegada",
    "301": "Denegada",
    "302": "Denegada",
}

TIPO_EVENTO_CANCELAMENTO = "110111"


# --------------------------------------------------------------------------- #
# utilidades de XML
# --------------------------------------------------------------------------- #
def _local(tag: str) -> str:
    """Remove o namespace de uma tag."""
    return tag.rsplit("}", 1)[-1]


def _child(el, nome):
    """Filho direto com o nome local informado."""
    if el is None:
        return None
    for c in list(el):
        if _local(c.tag) == nome:
            return c
    return None


def _desc(el, *caminho):
    """Desce por uma sequência de filhos diretos."""
    atual = el
    for nome in caminho:
        atual = _child(atual, nome)
        if atual is None:
            return None
    return atual


def _achar(el, nome):
    """Primeiro descendente (qualquer nível) com o nome local informado."""
    if el is None:
        return None
    for no in el.iter():
        if _local(no.tag) == nome:
            return no
    return None


def _txt(el, *caminho) -> str:
    """Texto de um elemento ou de um filho no caminho informado."""
    if not caminho:
        return (el.text or "").strip() if el is not None else ""
    no = _desc(el, *caminho)
    if no is None or no.text is None:
        return ""
    return no.text.strip()


def _num(el, *caminho) -> float:
    """Número decimal do XML (o padrão fiscal sempre usa ponto)."""
    bruto = _txt(el, *caminho)
    if not bruto:
        return 0.0
    try:
        return float(bruto)
    except ValueError:
        return 0.0


def _data_iso(valor: str) -> str:
    """Converte dhEmi/dVenc para 'AAAA-MM-DD'."""
    if not valor:
        return ""
    texto = valor.strip()
    try:
        return datetime.fromisoformat(texto[:19]).strftime("%Y-%m-%d")
    except ValueError:
        return texto[:10]


def _cst_icms(imposto) -> str:
    """Extrai o CST/CSOSN do grupo ICMS, qualquer que seja o subgrupo."""
    grupo = _child(imposto, "ICMS")
    if grupo is None:
        return ""
    for sub in list(grupo):
        cst = _txt(sub, "CST") or _txt(sub, "CSOSN")
        if cst:
            return cst
    return ""


# --------------------------------------------------------------------------- #
# parsers
# --------------------------------------------------------------------------- #
def _parse_nfe(raiz, caminho: Path, hash_arquivo: str) -> dict:
    inf = _achar(raiz, "infNFe")
    if inf is None:
        return {"tipo": "erro", "mensagem": "infNFe não encontrado", "arquivo": str(caminho)}

    chave = (inf.get("Id") or "").strip()
    if chave.upper().startswith("NFE"):
        chave = chave[3:]
    if not re.fullmatch(r"\d{44}", chave or ""):
        chave = _txt(_achar(raiz, "infProt"), "chNFe")
    if not re.fullmatch(r"\d{44}", chave or ""):
        chave = "S/CH/" + hash_arquivo[:34]

    ide = _child(inf, "ide")
    emit = _child(inf, "emit")
    dest = _child(inf, "dest")
    totais = _desc(inf, "total", "ICMSTot")
    protocolo = _achar(raiz, "infProt")
    cstat = _txt(protocolo, "cStat")
    status = STATUS_PROTOCOLO.get(
        cstat, "Sem protocolo" if not cstat else "Outro")

    data = _data_iso(_txt(ide, "dhEmi") or _txt(ide, "dEmi"))
    try:
        ano = int(data[:4])
        mes = int(data[5:7])
    except (ValueError, IndexError):
        ano, mes = 0, 0

    itens: list[dict] = []
    cfops: list[str] = []
    for det in [c for c in list(inf) if _local(c.tag) == "det"]:
        prod = _child(det, "prod")
        imposto = _child(det, "imposto")
        cfop = _txt(prod, "CFOP")
        if cfop:
            cfops.append(cfop)
        itens.append(
            {
                "n_item": int(det.get("nItem") or 0),
                "cprod": _txt(prod, "cProd"),
                "xprod": _txt(prod, "xProd"),
                "ncm": _txt(prod, "NCM"),
                "cfop": cfop,
                "unidade": _txt(prod, "uCom"),
                "quantidade": _num(prod, "qCom"),
                "valor_unitario": _num(prod, "vUnCom"),
                "valor_total": _num(prod, "vProd"),
                "valor_desconto": _num(prod, "vDesc"),
                "cst": _cst_icms(imposto),
            }
        )

    duplicatas: list[dict] = []
    cobr = _child(inf, "cobr")
    if cobr is not None:
        for dup in [c for c in list(cobr) if _local(c.tag) == "dup"]:
            duplicatas.append(
                {
                    "numero": _txt(dup, "nDup"),
                    "vencimento": _data_iso(_txt(dup, "dVenc")),
                    "valor": _num(dup, "vDup"),
                }
            )

    cfop_predominante = max(set(cfops), key=cfops.count) if cfops else ""

    dados = {
        "chave": chave,
        "arquivo": str(caminho),
        "numero": _txt(ide, "nNF"),
        "serie": _txt(ide, "serie"),
        "modelo": _txt(ide, "mod"),
        "data_emissao": data,
        "ano": ano,
        "mes": mes,
        "tipo_operacao": int(_txt(ide, "tpNF") or 0),
        "natureza": _txt(ide, "natOp"),
        "emit_cnpj": _txt(emit, "CNPJ") or _txt(emit, "CPF"),
        "emit_nome": _txt(emit, "xNome"),
        "emit_uf": _txt(_child(emit, "enderEmit"), "UF"),
        "emit_crt": _txt(emit, "CRT"),
        "dest_cnpj": _txt(dest, "CNPJ") or _txt(dest, "CPF"),
        "dest_nome": _txt(dest, "xNome"),
        "valor_produtos": _num(totais, "vProd"),
        "valor_frete": _num(totais, "vFrete"),
        "valor_seguro": _num(totais, "vSeg"),
        "valor_desconto": _num(totais, "vDesc"),
        "valor_outros": _num(totais, "vOutro"),
        "valor_total": _num(totais, "vNF"),
        "valor_icms": _num(totais, "vICMS"),
        "valor_ipi": _num(totais, "vIPI"),
        "valor_pis": _num(totais, "vPIS"),
        "valor_cofins": _num(totais, "vCOFINS"),
        "valor_st": _num(totais, "vST"),
        "valor_icms_st": _num(totais, "vICMSST"),
        "valor_aprox_trib": _num(totais, "vTotTrib"),
        "cfop": cfop_predominante,
        "qtd_itens": len(itens),
        "status": status,
    }
    return {"tipo": "nota", "dados": dados, "itens": itens, "duplicatas": duplicatas}


def _parse_evento(raiz, caminho: Path) -> dict:
    eventos: list[dict] = []
    for inf in [n for n in raiz.iter() if _local(n.tag) == "infEvento"]:
        eventos.append(
            {
                "chave": _txt(inf, "chNFe"),
                "tipo_evento": _txt(inf, "tpEvento"),
                "sequencia": _txt(inf, "nSeqEvento"),
                "data": _data_iso(_txt(inf, "dhEvento")),
            }
        )
    if not eventos:
        return {"tipo": "ignorado", "mensagem": "Evento sem infEvento", "arquivo": str(caminho)}
    cancelamentos = sorted(
        {e["chave"] for e in eventos if e["tipo_evento"] == TIPO_EVENTO_CANCELAMENTO})
    return {
        "tipo": "evento",
        "arquivo": str(caminho),
        "eventos": eventos,
        "cancelamentos": [c for c in cancelamentos if c],
    }


def parse_arquivo(caminho: Path, hash_arquivo: str = "") -> dict:
    """Lê um XML e devolve um dicionário normalizado.

    Retorno:
      {"tipo": "nota", "dados": {...}, "itens": [...], "duplicatas": [...]}
      {"tipo": "evento", "cancelamentos": [...]}
      {"tipo": "erro" | "ignorado", "mensagem": "..."}
    """
    caminho = Path(caminho)
    try:
        conteudo = caminho.read_bytes()
    except OSError as exc:
        return {"tipo": "erro", "mensagem": f"Falha ao ler arquivo: {exc}", "arquivo": str(caminho)}

    if not hash_arquivo:
        hash_arquivo = hashlib.sha1(conteudo).hexdigest()

    try:
        raiz = ET.fromstring(conteudo)
    except ET.ParseError as exc:
        return {"tipo": "erro", "mensagem": f"XML inválido: {exc}", "arquivo": str(caminho)}

    tag = _local(raiz.tag)
    if tag in ("nfeProc", "NFe"):
        return _parse_nfe(raiz, caminho, hash_arquivo)
    if tag in ("procEventoNFe", "evento", "envEvento"):
        return _parse_evento(raiz, caminho)
    return {"tipo": "ignorado", "mensagem": f"Raiz <{tag}> não é NF-e", "arquivo": str(caminho)}
