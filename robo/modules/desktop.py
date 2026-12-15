"""Lancamento de pagamentos aprovados no ERP desktop via PyAutoGUI."""

from __future__ import annotations

import csv
import logging
import shutil
import subprocess
import time
from pathlib import Path

from config.settings import Config
from modules.estado import GerenciadorEstado


def carregar_aprovados(caminho_csv: Path) -> list[dict[str, str]]:
    """Le lote_resultado.csv e retorna apenas registros APROVADO na ordem."""
    if not caminho_csv.exists():
        raise FileNotFoundError(f"Arquivo de lote nao encontrado: {caminho_csv}")
    with open(caminho_csv, "r", encoding="utf-8", newline="") as fh:
        return [
            linha for linha in csv.DictReader(fh)
            if (linha.get("status") or "").strip() == "APROVADO"
        ]


def formatar_valor_erp(valor: str) -> str:
    """Converte valor decimal com ponto para virgula sem separador de milhar."""
    return f"{float(valor):.2f}".replace(".", ",")


def _ativar_janela_linux(titulo: str) -> bool:
    """Localiza e ativa a janela no Linux X11 utilizando wmctrl."""
    if not shutil.which("wmctrl"):
        return False
    listagem = subprocess.run(["wmctrl", "-l"], capture_output=True, text=True, check=False)
    if listagem.returncode != 0 or titulo not in listagem.stdout:
        return False
    ativacao = subprocess.run(["wmctrl", "-a", titulo], check=False)
    return ativacao.returncode == 0


def ativar_janela_erp(titulo: str, pyautogui_mod: object) -> bool:
    """Localiza e coloca em foco a janela do ERP desktop."""
    if _ativar_janela_linux(titulo):
        time.sleep(0.5)
        return True
    getter = getattr(pyautogui_mod, "getWindowsWithTitle", None)
    if callable(getter):
        janelas = getter(titulo)
        if janelas:
            janelas[0].activate()
            time.sleep(0.5)
            return True
    return False


def _digitar_pagamento(pag: dict[str, str], pyautogui_mod: object) -> None:
    """Preenche os campos do formulario do ERP via teclado e envia com Enter."""
    campos = (
        pag["id_pagamento"].strip(),
        pag["cnpj"].strip(),
        formatar_valor_erp(pag["valor"]),
        pag["vencimento"].strip(),
    )
    for idx, valor in enumerate(campos):
        pyautogui_mod.write(valor, interval=0.03)
        if idx < len(campos) - 1:
            pyautogui_mod.press("tab")
    pyautogui_mod.press("enter")
    time.sleep(0.3)


def executar_desktop(
    cfg: Config, estado: GerenciadorEstado, logger: logging.Logger
) -> int:
    """Lanca pagamentos aprovados no ERP desktop e salva capturas de tela."""
    import pyautogui

    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = cfg.pyautogui_pause
    aprovados = carregar_aprovados(cfg.saida_dir / "lote_resultado.csv")
    if not ativar_janela_erp(cfg.erp_window_title, pyautogui):
        msg = f"Janela do ERP '{cfg.erp_window_title}' nao encontrada."
        logger.error("[DESKTOP] %s", msg)
        raise RuntimeError(msg)
    cfg.evidencias_dir.mkdir(parents=True, exist_ok=True)
    pyautogui.screenshot(str(cfg.evidencias_dir / "desktop_antes.png"))
    lancados = 0
    for pag in aprovados:
        id_pag = pag["id_pagamento"].strip()
        if estado.desktop_ja_lancado(id_pag):
            logger.info("[DESKTOP] %s ja lancado no estado local.", id_pag)
            continue
        _digitar_pagamento(pag, pyautogui)
        estado.registrar_desktop(id_pag)
        lancados += 1
        logger.info("[DESKTOP] Pagamento %s lancado.", id_pag)
    pyautogui.screenshot(str(cfg.evidencias_dir / "desktop_depois.png"))
    logger.info("[DESKTOP] Total de registros lancados: %d.", lancados)
    return lancados
