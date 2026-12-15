"""Carregamento tipado das configuracoes via variaveis de ambiente."""

from __future__ import annotations

import os
from dataclasses import dataclass, fields
from pathlib import Path

from dotenv import load_dotenv

ROBO_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = ROBO_DIR.parent
CAMPOS_SENSIVEIS = {"portal_senha", "erp_api_token", "smtp_senha"}


def converter_bool(valor: str | None, padrao: bool = False) -> bool:
    """Converte texto de ambiente em booleano."""
    if valor is None or not valor.strip():
        return padrao
    texto = valor.strip().lower()
    if texto in {"true", "1", "sim", "yes", "on"}:
        return True
    if texto in {"false", "0", "nao", "não", "no", "off"}:
        return False
    raise ValueError(f"Valor booleano invalido: {valor!r}")


def converter_int(valor: str | None, padrao: int) -> int:
    """Converte texto de ambiente em inteiro."""
    return int(valor.strip()) if valor and valor.strip() else padrao


def converter_float(valor: str | None, padrao: float) -> float:
    """Converte texto de ambiente em float."""
    if valor is None or not valor.strip():
        return padrao
    return float(valor.strip().replace(",", "."))


def _carregar_dotenv() -> None:
    """Carrega o .env local sem sobrescrever variaveis ja definidas."""
    env_local = ROBO_DIR / ".env"
    load_dotenv(dotenv_path=env_local if env_local.exists() else None, override=False)


def _resolver_caminho(var_name: str, padrao: Path) -> Path:
    """Resolve caminho definido no ambiente ou retorna o padrao."""
    bruto = os.getenv(var_name, "").strip()
    if not bruto:
        return padrao
    caminho = Path(bruto)
    return caminho if caminho.is_absolute() else (ROBO_DIR / caminho).resolve()


@dataclass(frozen=True)
class Config:
    """Armazena as configuracoes tipadas da aplicacao."""

    bot_name: str
    aluno_ra: str
    max_retries: int
    timeout_segundos: float
    modo_producao: bool
    limite_alcada: float
    limite_marketing: float
    base_url: str
    portal_url: str
    catalogo_url: str
    cotacao_api_url: str
    erp_api_url: str
    portal_usuario: str
    portal_senha: str
    erp_api_token: str
    smtp_host: str
    smtp_port: int
    smtp_use_tls: bool
    smtp_usuario: str
    smtp_senha: str
    email_remetente: str
    email_destinatario: str
    erp_workers: int
    selenium_browser: str
    selenium_headless: bool
    pyautogui_pause: float
    erp_window_title: str
    dados_dir: Path
    saida_dir: Path
    estado_dir: Path

    @property
    def lotes_dir(self) -> Path:
        return self.dados_dir / "lotes"

    @property
    def faturas_dir(self) -> Path:
        return self.dados_dir / "faturas"

    @property
    def fornecedores_xlsx(self) -> Path:
        return self.dados_dir / "fornecedores.xlsx"

    @property
    def evidencias_dir(self) -> Path:
        return self.saida_dir / "evidencias"

    @property
    def logs_dir(self) -> Path:
        return self.saida_dir / "logs"

    @property
    def log_file(self) -> Path:
        return self.logs_dir / "robo.log"

    @property
    def estado_file(self) -> Path:
        return self.estado_dir / "estado.json"

    @property
    def user_agent(self) -> str:
        return f"ContaFacilBot/1.0 (RA {self.aluno_ra})"


def carregar_config() -> Config:
    """Le o ambiente e retorna uma instancia tipada de Config."""
    _carregar_dotenv()
    base = os.getenv("BASE_URL", "http://localhost:8000").rstrip("/")
    return Config(
        bot_name=os.getenv("BOT_NAME", "ContaFacilRPA").strip(),
        aluno_ra=os.getenv("ALUNO_RA", "3917176").strip(),
        max_retries=converter_int(os.getenv("MAX_RETRIES"), 4),
        timeout_segundos=converter_float(os.getenv("TIMEOUT_SEGUNDOS"), 15.0),
        modo_producao=converter_bool(os.getenv("MODO_PRODUCAO"), False),
        limite_alcada=converter_float(os.getenv("LIMITE_ALCADA"), 10000.00),
        limite_marketing=converter_float(os.getenv("LIMITE_MARKETING"), 5000.00),
        base_url=base,
        portal_url=os.getenv("PORTAL_URL", f"{base}/portal/login.html").strip(),
        catalogo_url=os.getenv("CATALOGO_URL", f"{base}/catalogo/").strip(),
        cotacao_api_url=os.getenv("COTACAO_API_URL", f"{base}/api/cotacao").rstrip("/"),
        erp_api_url=os.getenv("ERP_API_URL", f"{base}/api/erp/lancamentos").strip(),
        portal_usuario=os.getenv("PORTAL_USUARIO", "").strip(),
        portal_senha=os.getenv("PORTAL_SENHA", "").strip(),
        erp_api_token=os.getenv("ERP_API_TOKEN", "").strip(),
        smtp_host=os.getenv("SMTP_HOST", "localhost").strip(),
        smtp_port=converter_int(os.getenv("SMTP_PORT"), 1025),
        smtp_use_tls=converter_bool(os.getenv("SMTP_USE_TLS"), False),
        smtp_usuario=os.getenv("SMTP_USUARIO", "").strip(),
        smtp_senha=os.getenv("SMTP_SENHA", "").strip(),
        email_remetente=os.getenv("EMAIL_REMETENTE", "robo@contafacil.local").strip(),
        email_destinatario=os.getenv("EMAIL_DESTINATARIO", "gestor@contafacil.local").strip(),
        erp_workers=max(2, converter_int(os.getenv("ERP_WORKERS"), 3)),
        selenium_browser=os.getenv("SELENIUM_BROWSER", "auto").strip().lower(),
        selenium_headless=converter_bool(os.getenv("SELENIUM_HEADLESS"), True),
        pyautogui_pause=converter_float(os.getenv("PYAUTOGUI_PAUSE"), 0.15),
        erp_window_title=os.getenv("ERP_WINDOW_TITLE", "ERP Legado - Contas a Pagar").strip(),
        dados_dir=_resolver_caminho("DADOS_DIR", REPO_ROOT / "dados"),
        saida_dir=_resolver_caminho("SAIDA_DIR", ROBO_DIR / "saida"),
        estado_dir=_resolver_caminho("ESTADO_DIR", ROBO_DIR / "estado"),
    )


def exibir_configuracao(cfg: Config) -> None:
    """Imprime cada configuracao com seu tipo e segredos mascarados."""
    print("=" * 72)
    print(f"Configuracao carregada - {cfg.bot_name}")
    print("=" * 72)
    for campo in fields(cfg):
        valor = getattr(cfg, campo.name)
        exibido = "****" if campo.name in CAMPOS_SENSIVEIS else valor
        print(f"{campo.name.upper():<22} = {exibido!r:<36} | tipo: {type(valor)}")
