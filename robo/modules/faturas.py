"""Extracao de faturas em PDF via Regex, cotacoes assincronas e relatorio Excel."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pdfplumber
import requests
from config.settings import Config
from modules.logger import mascarar_email
from modules.lote import apenas_digitos, formatar_cnpj, normalizar_data

RE_NUMERO = re.compile(r"\bNF-\d{4}-\d{4}\b")
RE_CNPJ_MASC = re.compile(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b")
RE_CNPJ_NUM = re.compile(r"(?:CNPJ|Supplier ID|Tax ID)[:\s]+(\d{14})\b", re.I)
RE_NIF = re.compile(r"(?:Tax ID|NIF)[:\s]+(\d{9})\b", re.I)
RE_EMISSAO = re.compile(
    r"(?:Emissao|Issue date|Date)[:\s]+(\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})", re.I
)
RE_VENC = re.compile(
    r"(?:Vencimento|Due date|Due)[:\s]+(\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})", re.I
)
RE_VALOR = re.compile(
    r"(?:VALOR\s+TOTAL|Total)[:\s]+(?:(?:R\$|USD|EUR)\s*)?([\d.,]+)", re.I
)
RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
CAMPOS_OBRIGATORIOS = (
    "numero", "documento", "emissao", "vencimento", "valor_original", "email_contato"
)


def parsear_valor_fatura(bruto: str) -> float | None:
    """Converte valor monetario em formato brasileiro ou internacional para float."""
    texto = (bruto or "").strip()
    if not texto:
        return None
    if "," in texto and "." in texto:
        if texto.rfind(",") > texto.rfind("."):
            texto = texto.replace(".", "").replace(",", ".")
        else:
            texto = texto.replace(",", "")
    elif "," in texto:
        texto = texto.replace(",", ".")
    try:
        return round(float(texto), 2)
    except ValueError:
        return None


def normalizar_documento(doc_bruto: str) -> str:
    """Formata CNPJ de 14 digitos com mascara ou preserva NIF de 9 digitos."""
    digitos = apenas_digitos(doc_bruto)
    if len(digitos) == 14:
        return formatar_cnpj(digitos)
    return digitos if len(digitos) == 9 else (doc_bruto or "").strip()


def _extrair_documento(texto: str) -> str | None:
    """Localiza CNPJ ou NIF no texto extraido da fatura."""
    for padrao in (RE_CNPJ_MASC, RE_CNPJ_NUM, RE_NIF):
        m = padrao.search(texto)
        if m:
            bruto = m.group(1) if padrao.groups else m.group(0)
            return normalizar_documento(bruto)
    return None


def extrair_campos_texto(texto: str) -> dict[str, Any]:
    """Aplica expressoes regulares no texto bruto da fatura para isolar os campos."""
    m_num = RE_NUMERO.search(texto)
    m_emi = RE_EMISSAO.search(texto)
    m_ven = RE_VENC.search(texto)
    m_val = RE_VALOR.search(texto)
    m_eml = RE_EMAIL.search(texto)
    return {
        "numero": m_num.group(0) if m_num else None,
        "documento": _extrair_documento(texto),
        "emissao": normalizar_data(m_emi.group(1)) if m_emi else None,
        "vencimento": normalizar_data(m_ven.group(1)) if m_ven else None,
        "valor_original": parsear_valor_fatura(m_val.group(1)) if m_val else None,
        "email_contato": m_eml.group(0).strip() if m_eml else None,
    }


def ler_texto_pdf(caminho: Path) -> str:
    """Extrai o texto de todas as paginas de um arquivo PDF."""
    with pdfplumber.open(caminho) as pdf:
        return "\n".join((pg.extract_text() or "") for pg in pdf.pages)


def carregar_fornecedores(caminho_xlsx: Path) -> dict[str, dict[str, str]]:
    """Carrega o cadastro de fornecedores indexado pelos digitos do documento."""
    df = pd.read_excel(caminho_xlsx, dtype=str)
    mapa: dict[str, dict[str, str]] = {}
    for _, linha in df.iterrows():
        chave = apenas_digitos(str(linha.get("documento", "")))
        if chave:
            mapa[chave] = {
                "razao_social": str(linha.get("razao_social", "")).strip(),
                "categoria": str(linha.get("categoria", "")).strip(),
                "moeda": str(linha.get("moeda", "BRL")).strip().upper(),
            }
    return mapa


def _buscar_cotacao_sync(moeda: str, base_url: str, timeout: float) -> tuple[str, float]:
    """Consulta a cotacao de uma moeda contra BRL via GET."""
    url = f"{base_url.rstrip('/')}/{moeda}-BRL"
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()
    dados = resp.json()
    chave = f"{moeda}BRL"
    return moeda, float(dados[chave]["bid"])


async def _buscar_cotacoes_async(
    moedas: list[str], base_url: str, timeout: float
) -> dict[str, float]:
    """Executa consultas de cotacao em paralelo usando asyncio.gather."""
    tarefas = [
        asyncio.to_thread(_buscar_cotacao_sync, m, base_url, timeout)
        for m in moedas
    ]
    pares = await asyncio.gather(*tarefas)
    return dict(pares)


def obter_cotacoes(cfg: Config, moedas: set[str], logger: logging.Logger) -> dict[str, float]:
    """Retorna mapa de cotacoes para BRL buscando moedas estrangeiras em paralelo."""
    cotacoes: dict[str, float] = {"BRL": 1.0}
    estrangeiras = sorted(m for m in moedas if m != "BRL")
    if not estrangeiras:
        return cotacoes
    inicio = time.perf_counter()
    obtidas = asyncio.run(
        _buscar_cotacoes_async(estrangeiras, cfg.cotacao_api_url, cfg.timeout_segundos)
    )
    duracao = time.perf_counter() - inicio
    cotacoes.update(obtidas)
    logger.info("[FATURAS] Cotacoes %s obtidas em paralelo em %.2fs.", estrangeiras, duracao)
    return cotacoes


def _processar_pdf(
    caminho: Path, fornecedores: dict[str, dict[str, str]], logger: logging.Logger
) -> tuple[dict[str, Any] | None, dict[str, str] | None]:
    """Extrai dados de um PDF e valida campos obrigatorios e cadastro."""
    try:
        texto = ler_texto_pdf(caminho)
    except Exception as exc:
        logger.error("[FATURAS] %s ilegivel: %s", caminho.name, exc)
        return None, {"arquivo": caminho.name, "motivo": "ARQUIVO_ILEGIVEL"}
    campos = extrair_campos_texto(texto)
    for campo in CAMPOS_OBRIGATORIOS:
        if campos.get(campo) is None:
            logger.warning("[FATURAS] %s sem campo obrigatorio: %s", caminho.name, campo)
            return None, {"arquivo": caminho.name, "motivo": f"CAMPO_AUSENTE:{campo}"}
    forn = fornecedores.get(apenas_digitos(campos["documento"]))
    if forn is None:
        logger.warning("[FATURAS] %s fornecedor nao cadastrado.", caminho.name)
        return None, {"arquivo": caminho.name, "motivo": "FORNECEDOR_NAO_CADASTRADO"}
    return {"arquivo": caminho.name, **campos, **forn}, None


def detectar_anomalias(faturas: list[dict[str, Any]], limite_alcada: float) -> list[dict[str, str]]:
    """Identifica duplicidade de numero, vencimento anterior a emissao e valor acima da alcada."""
    contagem = Counter(f["numero"] for f in faturas)
    anomalias: list[dict[str, str]] = []
    for f in faturas:
        if contagem[f["numero"]] > 1:
            anomalias.append({
                "arquivo": f["arquivo"], "tipo": "NUMERO_DUPLICADO",
                "detalhe": f"Numero {f['numero']} aparece em {contagem[f['numero']]} arquivos",
            })
        dt_emi = datetime.strptime(f["emissao"], "%d/%m/%Y")
        dt_ven = datetime.strptime(f["vencimento"], "%d/%m/%Y")
        if dt_ven < dt_emi:
            anomalias.append({
                "arquivo": f["arquivo"], "tipo": "VENCIMENTO_ANTES_EMISSAO",
                "detalhe": f"Vencimento {f['vencimento']} anterior a emissao {f['emissao']}",
            })
        if f["valor_brl"] > limite_alcada:
            anomalias.append({
                "arquivo": f["arquivo"], "tipo": "VALOR_ACIMA_ALCADA",
                "detalhe": f"Valor BRL {f['valor_brl']:.2f} acima da alcada {limite_alcada:.2f}",
            })
    return sorted(anomalias, key=lambda x: (x["arquivo"], x["tipo"]))


def montar_resumo_fornecedor(faturas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Agrupa quantidade e soma em reais das faturas por razao social."""
    totais: dict[str, dict[str, Any]] = {}
    for f in faturas:
        razao = f["razao_social"]
        atual = totais.setdefault(razao, {"razao_social": razao, "qtd_faturas": 0, "total_brl": 0.0})
        atual["qtd_faturas"] += 1
        atual["total_brl"] = round(atual["total_brl"] + float(f["valor_brl"]), 2)
    return sorted(totais.values(), key=lambda x: (-x["total_brl"], x["razao_social"]))


def exportar_excel_faturas(
    faturas: list[dict[str, Any]],
    pendencias: list[dict[str, str]],
    resumo: list[dict[str, Any]],
    anomalias: list[dict[str, str]],
    destino: Path,
) -> None:
    """Grava as quatro abas padronizadas no arquivo relatorio_faturas.xlsx."""
    cols_fat = [
        "arquivo", "numero", "documento", "razao_social", "categoria",
        "emissao", "vencimento", "moeda", "valor_original", "cotacao",
        "valor_brl", "email_contato",
    ]
    destino.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(destino, engine="openpyxl") as writer:
        pd.DataFrame(faturas, columns=cols_fat).to_excel(writer, sheet_name="faturas", index=False)
        pd.DataFrame(pendencias, columns=["arquivo", "motivo"]).to_excel(writer, sheet_name="pendencias", index=False)
        pd.DataFrame(resumo, columns=["razao_social", "qtd_faturas", "total_brl"]).to_excel(
            writer, sheet_name="resumo_fornecedor", index=False
        )
        pd.DataFrame(anomalias, columns=["arquivo", "tipo", "detalhe"]).to_excel(
            writer, sheet_name="anomalias", index=False
        )


def executar_faturas(cfg: Config, logger: logging.Logger) -> dict[str, Any]:
    """Processa todos os PDFs de faturas, converte moedas e gera o relatorio Excel."""
    fornecedores = carregar_fornecedores(cfg.fornecedores_xlsx)
    lidas, pendencias = [], []
    for pdf in sorted(cfg.faturas_dir.glob("*.pdf")):
        fat, pend = _processar_pdf(pdf, fornecedores, logger)
        if pend:
            pendencias.append(pend)
        elif fat:
            lidas.append(fat)
            logger.info("[FATURAS] %s (%s) | contato=%s", fat["numero"], fat["arquivo"], mascarar_email(fat["email_contato"]))
    cotacoes = obter_cotacoes(cfg, {f["moeda"] for f in lidas} | {"USD", "EUR"}, logger)
    for f in lidas:
        f["cotacao"] = cotacoes[f["moeda"]]
        f["valor_brl"] = round(float(f["valor_original"]) * f["cotacao"], 2)
    lidas.sort(key=lambda x: x["numero"])
    pendencias.sort(key=lambda x: x["arquivo"])
    resumo = montar_resumo_fornecedor(lidas)
    anomalias = detectar_anomalias(lidas, cfg.limite_alcada)
    exportar_excel_faturas(lidas, pendencias, resumo, anomalias, cfg.saida_dir / "relatorio_faturas.xlsx")
    return {"faturas": lidas, "pendencias": pendencias, "resumo": resumo, "anomalias": anomalias}
