# PDD — Automação de Contas a Pagar (ContaFacil BPO)

## 1. Matriz de Viabilidade por Etapa

| Etapa | Regras Claras | Dados Estruturados | Volume / Repetição | Estabilidade do Sistema | Decisão | Justificativa |
|---|:---:|:---:|:---:|:---:|:---:|---|
| Lotes CSV (`lote`) | Alta | Média (CSV sujo) | Alto / Diário | Alta (arquivos locais) | Automatizar | Regras determinísticas de CNPJ, alçada e categoria; normalização elimina erros de digitação. |
| ERP Desktop (`desktop`) | Alta | Alta (CSV limpo) | Médio / Diário | Média (GUI Tkinter) | Automatizar | Sem API no ERP legado; PyAutoGUI com foco de janela e evidências reduz horas de digitação manual. |
| Catálogo (`catalogo`) | Alta | Alta (HTML) | Médio / Semanal | Alta (HTML estático) | Automatizar | Coleta paginada rápida via HTTP respeitando `robots.txt` e `Crawl-delay`. |
| Faturas PDF (`faturas`) | Alta | Média (3 leiautes) | Alto / Diário | Alta (PDF + API) | Automatizar | Regex cobre os 3 leiautes e isola PDFs corrompidos/incompletos na aba `pendencias`. |
| API do ERP (`erp`) | Alta | Alta (JSON) | Alto / Diário | Média (erros `503`) | Automatizar | Fila + workers + retry exponencial absorvem instabilidades e eliminam lançamento manual. |
| Portal Web (`portal`) | Alta | Alta (DOM/JS) | Médio / Diário | Média (AJAX/iframe) | Automatizar | Selenium com `WebDriverWait` aprova dentro da alçada e escala acima da alçada para humano. |
| E-mail Resumo (`email`) | Alta | Alta (métricas) | Diário | Alta (SMTP) | Automatizar | Consolidação automática com anexo garante visibilidade imediata ao gestor financeiro. |
| Itens acima da alçada / Anomalias | Baixa (julgamento) | Variável | Baixo / Exceção | N/A | Não automatizar | Exige análise humana, negociação com fornecedor ou aprovação diretiva. |

## 2. Fluxo AS-IS e TO-BE

### AS-IS (Processo Manual Atual)
1. Analista abre planilhas CSV de lotes, corrige formatos de moeda/data/CNPJ manualmente e verifica alçadas.
2. Digita cada pagamento aprovado um a um no ERP legado desktop.
3. Navega manualmente pelas páginas do catálogo de preços para atualizar planilhas de referência.
4. Abre cada PDF de fatura, copia campos para o Excel, consulta cotações USD/EUR em sites externos e calcula o valor em reais.
5. Lança faturas uma a uma na API/tela do ERP, lidando com quedas temporárias (`503`) sem controle formal.
6. Acessa o Portal de Fornecedores, pagina faturas pendentes, seleciona centro de custo, preenche observação, confirma e anota protocolos.
7. Monta manualmente o e-mail de resumo e anexa a planilha consolidada para o gestor.

### TO-BE (Processo Automatizado)
1. `lote`: lê e normaliza os CSVs, valida dígitos do CNPJ, cruza categoria em `fornecedores.xlsx` e gera `lote_resultado.csv`.
2. `desktop`: com a janela do ERP legado aberta, ativa o foco, captura evidência inicial, digita apenas registros `APROVADO` ainda não lançados e captura evidência final.
3. `catalogo`: consulta `/robots.txt`, respeita `Crawl-delay`, raspa todas as páginas e exporta `catalogo.csv`.
4. `faturas`: extrai campos dos PDFs via Regex, busca cotações `USD`/`EUR` em paralelo via `asyncio`, classifica pendências/anomalias e gera `relatorio_faturas.xlsx` (4 abas).
5. `erp`: enfileira faturas lidas em `queue.Queue`, envia em paralelo com workers e backoff exponencial em `503`, salvando progresso em `estado.json` e `lancamentos_erp.csv`.
6. `portal`: autentica via Selenium, extrai tabela paginada (`portal_pendencias.csv`), aprova faturas dentro da alçada (Select, iframe, confirm, nova aba) e grava `portal_aprovacoes.csv`.
7. `email`: agrega métricas dos arquivos de saída e envia resumo por SMTP com `relatorio_faturas.xlsx` em anexo.

## 3. Regras de Negócio e Exceções

### Decisões Autônomas do Robô
- **Lotes:** normaliza valores/datas/CNPJs; aprova (`APROVADO`) registros com CNPJ válido e dentro das alçadas; rejeita CNPJ inválido (`REJEITADO_CADASTRO`); interrompe o lote atual em valor inválido ou `<= 0` (`ERRO_CRITICO`) marcando o restante do lote como `NAO_PROCESSADO`.
- **Faturas PDF:** converte `USD`/`EUR` para `BRL` via cotação `bid` e consolida totais por fornecedor.
- **ERP API:** trata HTTP `201` como `LANCADO`, `409` como `JA_LANCADO`, repete apenas `503`/conexão até `MAX_RETRIES`, e marca `400`/`401` como `FALHA` sem retentativa.
- **Portal:** aprova automaticamente faturas com `valor <= LIMITE_ALCADA` mapeando categoria para centro de custo (`CC-100` a `CC-500`).

### Itens Devolvidos para Análise Humana
- **Lotes (`AUDITORIA`):** valor `> LIMITE_ALCADA` (padrão `10000.00`) ou categoria `Marketing` com valor `> LIMITE_MARKETING` (padrão `5000.00`).
- **Portal (`AGUARDANDO_HUMANO`):** faturas pendentes com valor superior a `LIMITE_ALCADA`.
- **Pendências de Fatura:** `ARQUIVO_ILEGIVEL`, `CAMPO_AUSENTE:<campo>` e `FORNECEDOR_NAO_CADASTRADO`.
- **Anomalias de Fatura:** `NUMERO_DUPLICADO`, `VENCIMENTO_ANTES_EMISSAO` e `VALOR_ACIMA_ALCADA` (registradas na aba `anomalias` para revisão).

## 4. Sistemas, Credenciais e Entradas/Saídas

| Etapa | Sistema Alvo | Credencial (via `.env`) | Entradas | Saídas |
|---|---|---|---|---|
| `lote` | Sistema de arquivos local | Nenhuma | `dados/lotes/*.csv`, `dados/fornecedores.xlsx` | `robo/saida/lote_resultado.csv` |
| `desktop` | ERP Legado (Tkinter) | Nenhuma (janela local) | `robo/saida/lote_resultado.csv` | Lançamentos no ERP + `saida/evidencias/desktop_{antes,depois}.png` |
| `catalogo` | Catálogo HTTP | `USER_AGENT` (identificação) | `CATALOGO_URL`, `/robots.txt` | `robo/saida/catalogo.csv` |
| `faturas` | API de Cotação REST | Nenhuma | `dados/faturas/*.pdf`, `dados/fornecedores.xlsx` | `robo/saida/relatorio_faturas.xlsx` (4 abas) |
| `erp` | API do ERP REST | `ERP_API_TOKEN` (Bearer) | Aba `faturas` do Excel | `robo/saida/lancamentos_erp.csv` + `estado.json` |
| `portal` | Portal de Fornecedores | `PORTAL_USUARIO`, `PORTAL_SENHA` | Pendências web | `portal_pendencias.csv`, `portal_aprovacoes.csv` + `estado.json` |
| `email` | Servidor SMTP | `SMTP_USUARIO`, `SMTP_SENHA` | CSVs e Excel em `robo/saida/` | E-mail de resumo com anexo Excel |

## 5. Controles e Riscos

### Limite de Alçada e Governança
- Os tetos `LIMITE_ALCADA` e `LIMITE_MARKETING` são definidos pela **Diretoria Financeira / Controladoria** da ContaFacil BPO e configurados exclusivamente via variáveis de ambiente (`.env`), sem valores fixos no código.
- Alterações de alçada devem exigir aprovação formal e trilha de auditoria no cofre de segredos/pipeline de deploy.

### Segregação de Funções (SoD)
- **Risco identificado:** no desenho atual, o mesmo robô que lança faturas no ERP (`erp`) também executa aprovações no Portal de Fornecedores (`portal`). Isso viola o princípio de segregação de funções: um erro de extração ou comprometimento das credenciais do robô poderia lançar e aprovar pagamentos indevidos sem segunda barreira.
- **Recomendação à empresa:** separar as identidades e contas de serviço em dois perfis distintos (um robô de **lançamento/triagem** e um fluxo de **aprovação** com dupla custódia), manter teto conservador de alçada automática, exigir revisão humana obrigatória para todas as anomalias/pendências e auditar periodicamente os logs rotativos com mascaramento LGPD.

### Duplicidade, Interrupção no Meio e Divergência de Estado
- **Prevenção de duplicidade:** cada item concluído em `erp`, `portal` e `desktop` é gravado imediatamente de forma atômica em `robo/estado/estado.json`. Em reexecuções, o robô consulta o estado local e pula itens concluídos (`JA_LANCADO` com `0` tentativas no ERP; preserva `centro_custo` e `protocolo` no Portal).
- **Interrupção no meio (`Ctrl+C` ou queda de rede):** como o estado é persistido item a item (com escrita em arquivo temporário + substituição atômica), reiniciar o robô retoma exatamente do próximo item pendente sem corromper o JSON nem duplicar lançamentos anteriores.
- **Divergência entre `estado.json` e o sistema-alvo:** se o `estado.json` registrar um item como concluído mas o ERP/Portal tiver sido resetado ou perdido o registro, o robô pulará o envio silenciosamente na execução padrão. Para corrigir essa divergência, deve-se executar `python main.py tudo --limpar-estado` (que apaga o estado local antes de rodar); no ERP, itens que já existem de fato retornam HTTP `409` (`JA_LANCADO`) sem duplicar, reconciliando estado local e servidor com segurança. Em produção, recomenda-se também uma rotina periódica de conciliação consultando a API de consulta (`GET`) do ERP antes de confiar apenas no cache local.
