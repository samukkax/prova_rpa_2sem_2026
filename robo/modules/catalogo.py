"""Raspa o catalogo de precos respeitando robots.txt e paginacao."""

from __future__ import annotations

import csv
import logging
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup
from config.settings import Config

COLUNAS_CATALOGO = ["sku", "nome", "fornecedor", "preco", "em_promocao"]


def limpar_texto(texto: str) -> str:
    """Remove espacos extras e quebras de linha de um texto."""
    return re.sub(r"\s+", " ", texto or "").strip()


def parsear_preco_brl(texto_preco: str) -> float | None:
    """Converte preco em formato monetario para float decimal."""
    limpo = re.sub(r"(?i)R\$\s*", "", limpar_texto(texto_preco)).replace(" ", "")
    if "," in limpo:
        limpo = limpo.replace(".", "").replace(",", ".")
    try:
        return round(float(limpo), 2)
    except ValueError:
        return None


def carregar_robots(
    base_url: str, user_agent: str, timeout: float
) -> tuple[RobotFileParser, float]:
    """Carrega o robots.txt do servidor e retorna parser e crawl-delay."""
    robots_url = f"{base_url.rstrip('/')}/robots.txt"
    rp = RobotFileParser()
    rp.set_url(robots_url)
    delay = 0.0
    resp = requests.get(robots_url, headers={"User-Agent": user_agent}, timeout=timeout)
    resp.raise_for_status()
    linhas = resp.text.splitlines()
    rp.parse(linhas)
    for linha in linhas:
        if linha.lower().startswith("crawl-delay:"):
            try:
                delay = max(0.0, float(linha.split(":", 1)[1].strip()))
            except ValueError:
                pass
    return rp, delay


def extrair_card_produto(card: Any) -> dict[str, str] | None:
    """Extrai os dados de um card de produto do catalogo."""
    sku = limpar_texto(card.get("data-sku") or "")
    if not sku:
        el_sku = card.select_one(".sku")
        sku = limpar_texto(el_sku.get_text()) if el_sku else ""
    el_nome = card.select_one(".produto-nome")
    el_forn = card.select_one(".fornecedor")
    el_promo = card.select_one(".preco--promocional")
    el_reg = card.select_one(".preco--regular")
    el_preco = el_promo or el_reg
    valor = parsear_preco_brl(el_preco.get_text()) if el_preco else None
    if not sku or valor is None:
        return None
    return {
        "sku": sku, "nome": limpar_texto(el_nome.get_text() if el_nome else ""),
        "fornecedor": limpar_texto(el_forn.get_text() if el_forn else ""),
        "preco": f"{valor:.2f}", "em_promocao": "sim" if el_promo else "nao",
    }


def buscar_pagina_catalogo(
    url: str, rp: RobotFileParser, user_agent: str, timeout: float
) -> tuple[list[dict[str, str]], str | None]:
    """Busca uma pagina permitida do catalogo e retorna itens e proxima URL."""
    caminho = urlparse(url).path or "/"
    if not rp.can_fetch(user_agent, caminho):
        raise PermissionError(f"Acesso bloqueado pelo robots.txt: {caminho}")
    resp = requests.get(url, headers={"User-Agent": user_agent}, timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"Status HTTP inesperado {resp.status_code} em {url}")
    sopa = BeautifulSoup(resp.text, "html.parser")
    itens = [it for c in sopa.select("article.produto-card") if (it := extrair_card_produto(c))]
    link = sopa.select_one("nav.paginacao a.proxima")
    prox = urljoin(url, link["href"]) if link and link.get("href") else None
    return itens, prox


def salvar_catalogo_csv(itens: list[dict[str, str]], destino: Path) -> None:
    """Ordena os produtos por sku e grava o arquivo CSV em UTF-8."""
    ordenados = sorted(itens, key=lambda x: x["sku"])
    destino.parent.mkdir(parents=True, exist_ok=True)
    with open(destino, "w", encoding="utf-8", newline="") as fh:
        escritor = csv.DictWriter(fh, fieldnames=COLUNAS_CATALOGO, lineterminator="\n")
        escritor.writeheader()
        escritor.writerows(ordenados)


def executar_catalogo(cfg: Config, logger: logging.Logger) -> list[dict[str, str]]:
    """Percorre todas as paginas do catalogo e salva catalogo.csv."""
    rp, delay = carregar_robots(cfg.base_url, cfg.user_agent, cfg.timeout_segundos)
    url: str | None = cfg.catalogo_url
    visitadas, coletados = set(), []
    while url and url not in visitadas:
        visitadas.add(url)
        itens, prox = buscar_pagina_catalogo(url, rp, cfg.user_agent, cfg.timeout_segundos)
        coletados.extend(itens)
        logger.info("[CATALOGO] %s -> %d itens", url, len(itens))
        url = prox
        if url and delay > 0:
            time.sleep(delay)
    destino = cfg.saida_dir / "catalogo.csv"
    salvar_catalogo_csv(coletados, destino)
    logger.info("Catalogo salvo em '%s' (%d itens).", destino, len(coletados))
    return coletados
