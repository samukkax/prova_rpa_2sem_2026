"""Ponto de entrada CLI e menu interativo do robo ContaFacil."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Callable

ROBO_DIR = Path(__file__).resolve().parent
if str(ROBO_DIR) not in sys.path:
    sys.path.insert(0, str(ROBO_DIR))

from config import Config, carregar_config, exibir_configuracao  # noqa: E402
from modules.catalogo import executar_catalogo  # noqa: E402
from modules.desktop import executar_desktop  # noqa: E402
from modules.email_sender import executar_email  # noqa: E402
from modules.erp import executar_erp  # noqa: E402
from modules.estado import GerenciadorEstado  # noqa: E402
from modules.faturas import executar_faturas  # noqa: E402
from modules.logger import configurar_logger  # noqa: E402
from modules.lote import executar_lotes  # noqa: E402
from modules.portal import executar_portal  # noqa: E402

Acao = Callable[[Config, GerenciadorEstado, logging.Logger], object]
ORDEM_TUDO = ("lote", "catalogo", "faturas", "erp", "portal", "email")

COMANDOS: dict[str, Acao] = {
    "config": lambda c, _e, _l: exibir_configuracao(c),
    "lote": lambda c, _e, log: executar_lotes(c, log),
    "desktop": lambda c, e, log: executar_desktop(c, e, log),
    "catalogo": lambda c, _e, log: executar_catalogo(c, log),
    "faturas": lambda c, _e, log: executar_faturas(c, log),
    "erp": lambda c, e, log: executar_erp(c, e, log),
    "portal": lambda c, e, log: executar_portal(c, e, log),
    "email": lambda c, _e, log: executar_email(c, log),
}


def executar_tudo(cfg: Config, estado: GerenciadorEstado, logger: logging.Logger) -> int:
    """Executa todas as etapas automaticas em sequencia registrando falhas."""
    falhas = 0
    for etapa in ORDEM_TUDO:
        codigo = executar_comando(etapa, cfg, estado, logger)
        if codigo != 0:
            falhas += 1
    return 0 if falhas == 0 else 1


def executar_comando(
    nome: str, cfg: Config, estado: GerenciadorEstado, logger: logging.Logger
) -> int:
    """Executa um comando isolado capturando excecoes sem expor traceback."""
    if nome == "tudo":
        return executar_tudo(cfg, estado, logger)
    acao = COMANDOS.get(nome)
    if acao is None:
        logger.error("Comando desconhecido: %s", nome)
        return 1
    try:
        acao(cfg, estado, logger)
        return 0
    except Exception as exc:
        logger.error("Falha na etapa '%s': %s", nome, exc)
        return 1


OPCOES_MENU = [
    ("1", "config", "Exibir configuracao carregada"),
    ("2", "lote", "Processar lotes de pagamento"),
    ("3", "desktop", "Lancar aprovados no ERP desktop"),
    ("4", "catalogo", "Raspar catalogo de precos"),
    ("5", "faturas", "Ler faturas PDF e gerar Excel"),
    ("6", "erp", "Lancar faturas na API do ERP"),
    ("7", "portal", "Extrair e aprovar faturas no portal"),
    ("8", "email", "Enviar resumo por e-mail"),
    ("9", "tudo", "Executar fluxo completo"),
]


def _exibir_menu() -> None:
    """Imprime as opcoes disponiveis do menu interativo."""
    print("\n=== ContaFacil BPO - Menu do Robo ===")
    for num, cmd, desc in OPCOES_MENU:
        print(f"  {num} - {cmd:<9} ({desc})")
    print("  0 - Sair")


def menu_interativo(cfg: Config, estado: GerenciadorEstado, logger: logging.Logger) -> int:
    """Executa o loop interativo do menu ate o usuario escolher sair."""
    mapa = {num: cmd for num, cmd, _ in OPCOES_MENU}
    while True:
        _exibir_menu()
        escolha = input("Opcao: ").strip()
        if escolha == "0":
            print("Encerrando robo.")
            return 0
        cmd = mapa.get(escolha)
        if not cmd:
            print("Opcao invalida.")
            continue
        executar_comando(cmd, cfg, estado, logger)


def main(argv: list[str] | None = None) -> int:
    """Inicializa configuracao, logger e despacha o comando ou menu."""
    parser = argparse.ArgumentParser(description="Robo de Contas a Pagar - ContaFacil BPO")
    parser.add_argument("comando", nargs="?", choices=[*COMANDOS.keys(), "tudo"])
    parser.add_argument("--limpar-estado", action="store_true")
    args = parser.parse_args(argv)
    try:
        cfg = carregar_config()
        logger = configurar_logger(cfg.log_file)
        estado = GerenciadorEstado(cfg.estado_file)
        if args.limpar_estado:
            estado.limpar()
            logger.info("Estado limpo antes da execucao.")
        if args.comando is None:
            return menu_interativo(cfg, estado, logger)
        return executar_comando(args.comando, cfg, estado, logger)
    except KeyboardInterrupt:
        print("\nExecucao interrompida pelo usuario.")
        return 130
    except Exception as exc:
        print(f"Erro fatal na inicializacao: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
