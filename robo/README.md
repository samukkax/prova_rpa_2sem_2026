# Robô de Contas a Pagar — ContaFacil BPO

Automação ponta a ponta de lotes de pagamento, ERP legado desktop, catálogo de preços, faturas PDF, lançamentos na API do ERP, aprovações no Portal de Fornecedores e envio de resumo por e-mail.

## Arquitetura e Fluxo

```text
main.py (CLI / Menu Interativo)
 ├── config/settings.py       --> Carrega e valida variáveis do .env
 ├── modules/logger.py        --> RotatingFileHandler (1 MB, 3 backups) + máscara LGPD
 ├── modules/estado.py        --> Persistência atômica/thread-safe em estado/estado.json
 ├── modules/lote.py          --> dados/lotes/*.csv + fornecedores.xlsx -> saida/lote_resultado.csv
 ├── modules/desktop.py       --> lote_resultado.csv (APROVADO) -> ERP Tkinter + evidencias/*.png
 ├── modules/catalogo.py      --> robots.txt + HTML paginado -> saida/catalogo.csv
 ├── modules/faturas.py       --> dados/faturas/*.pdf + cotações async -> saida/relatorio_faturas.xlsx
 ├── modules/erp.py           --> Queue + workers + retry 503 -> saida/lancamentos_erp.csv
 ├── modules/portal.py        --> Selenium (Select/iframe/confirm/aba) -> portal_{pendencias,aprovacoes}.csv
 └── modules/email_sender.py  --> Consolida métricas + anexo Excel -> SMTP
```

## Instalação

```bash
cd robo
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Configuração (`.env`)

Copie o modelo e preencha com as credenciais e URLs do ambiente (o `.env` está no `.gitignore` e nunca deve ser versionado):

```bash
cp .env.example .env
```

Principais variáveis: `BOT_NAME`, `ALUNO_RA`, `LIMITE_ALCADA`, `LIMITE_MARKETING`, `MAX_RETRIES`, `TIMEOUT_SEGUNDOS`, `MODO_PRODUCAO`, `PORTAL_USUARIO`, `PORTAL_SENHA`, `ERP_API_TOKEN`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USE_TLS`, `EMAIL_REMETENTE`, `EMAIL_DESTINATARIO`.

## Execução

Com o servidor alvo ativo (`python3 sistema/servidor.py --reset` na raiz do repositório):

```bash
cd robo
python main.py                        # menu interativo (0 para sair)
python main.py config                 # exibe configuração com tipos e segredos mascarados
python main.py lote                   # processa lotes de pagamento
python main.py desktop                # lança aprovados no ERP desktop (janela aberta)
python main.py catalogo               # raspa catálogo respeitando robots.txt
python main.py faturas                # lê PDFs, busca cotações em paralelo e gera Excel
python main.py erp                    # envia faturas à API do ERP com fila e retry
python main.py portal                 # extrai pendências e aprova faturas via Selenium
python main.py email                  # envia resumo consolidado com anexo Excel
python main.py tudo                   # executa lote, catalogo, faturas, erp, portal e email
python main.py tudo --limpar-estado   # apaga estado.json antes de executar
```

## Decisões e Limitações

### Decisões Técnicas
1. **`asyncio.to_thread` com `requests` para cotações (`modules/faturas.py`):** descartamos adicionar `aiohttp` ou `httpx` porque apenas duas moedas (`USD` e `EUR`) são consultadas em paralelo; `to_thread` entrega o mesmo ganho (~1,0s total) reutilizando `requests` e o mesmo timeout sem ampliar dependências.
2. **Persistência atômica em JSON (`modules/estado.py`) com `threading.Lock`:** descartamos gravar o progresso apenas ao final da execução (risco de duplicidade em `Ctrl+C`/queda de rede) e descartamos SQLite para manter o estado inspecionável em arquivo leve sem sobrecarga de schema.
3. **Retry seletivo com `tenacity` apenas em HTTP `503` e erros de conexão (`modules/erp.py`):** descartamos retentativa genérica para qualquer erro HTTP porque `400`, `401` e `409` são definitivos e desperdiçariam tentativas e tempo dos workers da fila.
4. **Foco da janela do ERP por título via `wmctrl` com fallback para `getWindowsWithTitle` (`modules/desktop.py`):** descartamos `locateOnScreen` com imagem de referência porque variações de DPI, tema ou resolução quebram o reconhecimento por pixel.

### Limitações Conhecidas
1. **Acoplamento ao X11 e ordem de `TAB` no ERP desktop (`modules/desktop.py`):** em ambientes Wayland puros o `wmctrl` não consegue ativar janelas, e qualquer alteração na ordem de foco dos campos do formulário Tkinter quebraria a digitação. *Como corrigir:* migrar para automação por acessibilidade nativa (AT-SPI no Linux / UI Automation via `pywinauto` no Windows) ou expor o lançamento via API.
2. **Extração de PDFs sem OCR (`modules/faturas.py`):** arquivos digitalizados como imagem (sem camada de texto) ou novos leiautes fora das expressões regulares atuais são desviados para a aba `pendencias`. *Como corrigir:* adicionar fallback de OCR (`pdf2image` + `pytesseract`) para PDFs sem texto extraível e cadastro de padrões de extração por fornecedor.
3. **Cache local de estado sem conciliação ativa (`estado.json`):** se o servidor do ERP/Portal perder registros após o estado local tê-los marcado como concluídos, uma reexecução sem `--limpar-estado` pulará esses itens. *Como corrigir:* consultar um endpoint de verificação (`GET`) antes de confiar apenas no estado local.
