"""Automacao do Portal de Fornecedores via Selenium."""

from __future__ import annotations

import csv
import logging
import shutil
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin

from selenium import webdriver
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.common.by import By
from selenium.webdriver.firefox.options import Options as FirefoxOptions
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait
from config.settings import Config
from modules.estado import GerenciadorEstado
from modules.lote import normalizar_valor

COLUNAS_PENDENCIAS = ["numero", "fornecedor", "cnpj", "categoria", "valor", "vencimento"]
COLUNAS_APROVACOES = ["numero", "centro_custo", "status", "protocolo"]
CENTROS_CUSTO = {
    "Tecnologia": "CC-100",
    "Limpeza": "CC-200",
    "Logistica": "CC-300",
    "Escritorio": "CC-400",
    "Marketing": "CC-500",
}


def _criar_chrome(headless: bool) -> webdriver.Chrome:
    """Instancia o driver do Chrome com opcoes seguras."""
    opts = ChromeOptions()
    if headless:
        opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--window-size=1440,900")
    return webdriver.Chrome(options=opts)


def _criar_firefox(headless: bool) -> webdriver.Firefox:
    """Instancia o driver do Firefox com opcoes seguras."""
    opts = FirefoxOptions()
    if headless:
        opts.add_argument("-headless")
    return webdriver.Firefox(options=opts)


def criar_driver(cfg: Config) -> Any:
    """Seleciona e instancia o navegador disponivel conforme a configuracao."""
    escolha = cfg.selenium_browser
    if escolha == "chrome":
        return _criar_chrome(cfg.selenium_headless)
    if escolha == "firefox":
        return _criar_firefox(cfg.selenium_headless)
    tem_chrome = any(shutil.which(b) for b in ("google-chrome", "chromium", "chromium-browser"))
    if tem_chrome:
        return _criar_chrome(cfg.selenium_headless)
    if shutil.which("firefox"):
        return _criar_firefox(cfg.selenium_headless)
    return _criar_chrome(cfg.selenium_headless)


def _fazer_login(driver: Any, wait: WebDriverWait, cfg: Config) -> None:
    """Realiza autenticacao no portal e aguarda redirecionamento para a listagem."""
    driver.get(cfg.portal_url)
    campo_user = wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "#usuario")))
    campo_pass = driver.find_element(By.CSS_SELECTOR, "#senha")
    campo_user.clear()
    campo_user.send_keys(cfg.portal_usuario)
    campo_pass.clear()
    campo_pass.send_keys(cfg.portal_senha)
    driver.find_element(By.XPATH, "//button[@id='entrar']").click()
    wait.until(EC.url_contains("faturas.html"))
    wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "#conteudo")))


def _ler_linhas_pagina(driver: Any) -> list[dict[str, str]]:
    """Extrai os registros da tabela de faturas da pagina atual."""
    linhas: list[dict[str, str]] = []
    for tr in driver.find_elements(By.CSS_SELECTOR, "#tabela-faturas tbody tr"):
        val_txt = tr.find_element(By.CSS_SELECTOR, "td.valor").text.strip()
        val_num = normalizar_valor(val_txt)
        linhas.append({
            "numero": tr.find_element(By.CSS_SELECTOR, "td.numero").text.strip(),
            "fornecedor": tr.find_element(By.CSS_SELECTOR, "td.fornecedor").text.strip(),
            "cnpj": tr.find_element(By.CSS_SELECTOR, "td.cnpj").text.strip(),
            "categoria": tr.find_element(By.CSS_SELECTOR, "td.categoria").text.strip(),
            "valor": f"{val_num:.2f}" if val_num is not None else val_txt,
            "vencimento": tr.find_element(By.CSS_SELECTOR, "td.vencimento").text.strip(),
        })
    return linhas


def _extrair_pendencias(driver: Any, wait: WebDriverWait) -> list[dict[str, str]]:
    """Percorre todas as paginas da tabela de pendencias clicando em Proxima."""
    pendencias: list[dict[str, str]] = []
    while True:
        wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "#conteudo")))
        info_atual = driver.find_element(By.CSS_SELECTOR, "#info-pagina").text.strip()
        pendencias.extend(_ler_linhas_pagina(driver))
        btn_prox = driver.find_element(By.XPATH, "//button[@id='proxima']")
        if not btn_prox.is_enabled():
            break
        btn_prox.click()
        wait.until(
            lambda d: d.find_element(By.CSS_SELECTOR, "#conteudo").is_displayed()
            and d.find_element(By.CSS_SELECTOR, "#info-pagina").text.strip() != info_atual
        )
    return pendencias


def _ler_protocolo_nova_aba(driver: Any, wait: WebDriverWait, aba_original: str) -> str:
    """Abre o link do comprovante em nova aba, le o protocolo e retorna a aba original."""
    link = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "#link-comprovante")))
    link.click()
    wait.until(lambda d: len(d.window_handles) > 1)
    nova_aba = next(h for h in driver.window_handles if h != aba_original)
    try:
        driver.switch_to.window(nova_aba)
        el_prot = wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "#protocolo")))
        return el_prot.text.strip()
    finally:
        driver.close()
        driver.switch_to.window(aba_original)


def _aprovar_uma_fatura(
    driver: Any, wait: WebDriverWait, fatura: dict[str, str], cfg: Config
) -> tuple[str, str]:
    """Preenche centro de custo e observacao no iframe, confirma e coleta protocolo."""
    cc = CENTROS_CUSTO[fatura["categoria"]]
    url = urljoin(cfg.portal_url, f"aprovar.html?numero={quote(fatura['numero'])}")
    driver.get(url)
    wait.until(
        lambda d: d.find_element(By.CSS_SELECTOR, "#centro-custo").is_enabled()
        and len(Select(d.find_element(By.CSS_SELECTOR, "#centro-custo")).options) > 1
    )
    Select(driver.find_element(By.CSS_SELECTOR, "#centro-custo")).select_by_value(cc)
    iframe = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#frame-observacao")))
    driver.switch_to.frame(iframe)
    campo_obs = wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "#observacao")))
    campo_obs.clear()
    campo_obs.send_keys(f"Aprovado pelo robo - RA {cfg.aluno_ra}")
    driver.switch_to.default_content()
    aba_original = driver.current_window_handle
    driver.find_element(By.XPATH, "//button[@id='aprovar']").click()
    alerta = wait.until(EC.alert_is_present())
    alerta.accept()
    protocolo = _ler_protocolo_nova_aba(driver, wait, aba_original)
    return cc, protocolo


def _salvar_csv(registros: list[dict[str, str]], colunas: list[str], destino: Path) -> None:
    """Grava lista de dicionarios em CSV UTF-8 com cabecalho."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    with open(destino, "w", encoding="utf-8", newline="") as fh:
        escritor = csv.DictWriter(fh, fieldnames=colunas, lineterminator="\n")
        escritor.writeheader()
        escritor.writerows(registros)


def _processar_aprovacao(
    driver: Any, wait: WebDriverWait, fatura: dict[str, str],
    cfg: Config, estado: GerenciadorEstado, logger: logging.Logger,
) -> dict[str, str]:
    """Decide e executa a aprovacao de uma fatura respeitando alcada e idempotencia."""
    num = fatura["numero"]
    if float(fatura["valor"]) > cfg.limite_alcada:
        logger.warning("[PORTAL] %s acima da alcada -> AGUARDANDO_HUMANO.", num)
        return {"numero": num, "centro_custo": "", "status": "AGUARDANDO_HUMANO", "protocolo": ""}
    salvo = estado.obter_portal(num)
    if salvo is not None:
        logger.info("[PORTAL] %s ja aprovada no estado local.", num)
        return {"numero": num, "centro_custo": salvo["centro_custo"], "status": "APROVADA", "protocolo": salvo["protocolo"]}
    cc, prot = _aprovar_uma_fatura(driver, wait, fatura, cfg)
    estado.registrar_portal(num, cc, prot)
    logger.info("[PORTAL] %s aprovada (%s) protocolo=%s.", num, cc, prot)
    return {"numero": num, "centro_custo": cc, "status": "APROVADA", "protocolo": prot}


def executar_portal(
    cfg: Config, estado: GerenciadorEstado, logger: logging.Logger
) -> dict[str, list[dict[str, str]]]:
    """Executa login, extracao de pendencias e aprovacao das faturas elegiveis."""
    driver = criar_driver(cfg)
    wait = WebDriverWait(driver, cfg.timeout_segundos)
    pendencias, aprovacoes = [], []
    try:
        _fazer_login(driver, wait, cfg)
        pendencias = _extrair_pendencias(driver, wait)
        _salvar_csv(pendencias, COLUNAS_PENDENCIAS, cfg.saida_dir / "portal_pendencias.csv")
        for fat in pendencias:
            try:
                aprovacoes.append(_processar_aprovacao(driver, wait, fat, cfg, estado, logger))
            except Exception as exc:
                logger.error("[PORTAL] Falha na fatura %s: %s", fat.get("numero"), exc)
    finally:
        driver.quit()
    _salvar_csv(aprovacoes, COLUNAS_APROVACOES, cfg.saida_dir / "portal_aprovacoes.csv")
    return {"pendencias": pendencias, "aprovacoes": aprovacoes}
