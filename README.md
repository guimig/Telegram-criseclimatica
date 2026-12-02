# Telegram-criseclimatica

Bot separado para notificar no grupo Telegram **mudanças de nível de risco consultivo de Araquari**, a partir dos JSON públicos do [Observatório do Tempo e Clima](https://guimig.github.io/criseclimatica/).

## Como funciona

O cron-job.org dispara a GitHub Action a cada dez minutos. O agendamento nativo do GitHub é uma contingência: a cada dez minutos, verifica se houve sucesso confirmado de um disparo externo nos últimos 15 minutos; somente quando não houve, ou quando a consulta ao histórico falhar, executa o monitor. São validados identidade do município, natureza consultiva, atualidade (até duas horas), integridade e compatibilidade entre horários de publicação. A fonte de verdade é dashboard.risk_classification; o bot não recalcula risco e não atribui nível oficial.

O histórico identifica episódios amostrados de mudança e pode recuperar alterações entre duas verificações. Uma mensagem informa nível anterior e atual, subida/redução, data da coleta e os fundamentos do nível (com prioridade para avisos oficiais). Episódios recuperados são marcados como históricos e não são apresentados como risco atual. O estado parcial significa **Sem classificação**, e não normalidade.

**Continuidade de risco:** a manutenção da mesma cor só é comunicada quando surge uma **situação meteorológica materialmente nova**, não apenas um novo arquivo, ID ou fonte. O robô agrupa avisos, previsões e sinais **por dia e fenômeno**. Assim, um aviso INMET de tempestade para 18/11 e uma previsão de trovoadas para o mesmo dia representam um único cenário; um aviso para 19/11 representa um novo período relevante.

**Prioridade territorial:** publicações apenas regionais da Epagri/Ciram, sem confirmação da inclusão de Araquari, podem contextualizar o cenário, mas **não acionam isoladamente** uma mensagem de continuidade. A classificação do Observatório não é alterada.

**Consolidação:** novidades com o nível mantido aguardam aproximadamente **30 minutos** para que informações publicadas próximas sejam reunidas numa mensagem. Mudanças do nível consultivo e agravamentos relevantes de severidade são comunicados imediatamente. Se a informação deixa de sustentar o nível antes da janela, não é enviada como fato atual.

**Mensagens:** síntese curta, identificação do dia/risco/abrangência, nível consultivo e **um único link para o Observatório**. URLs técnicas, RSS, links diretos aos avisos e avisos de ausência de link não são enviados ao Telegram. As fontes originais permanecem consultáveis no site.

**Persistência:** `bot-state/state.json` preserva os episódios anteriores e as assinaturas legadas de evidências. A versão atual acrescenta `material_initialized`, `announced_situations` e `pending_situations`. Os registros comunicados são conservados por até 45 dias (limite de 500) e uma fila persistente retém o horário da primeira identificação. Na **primeira execução da nova versão**, os eventos já presentes são registrados **silenciosamente**, sem reenviar notificações anteriores.

A primeira execução de um repositório novo registra o nível inicial. Esse comportamento também evita apresentar um cenário antigo como mudança recém-ocorrida.

## Ativação

1. Crie um bot com [@BotFather](https://t.me/BotFather), adicione-o ao grupo e conceda permissão de enviar mensagens.
2. Descubra o identificador do grupo (chat_id) com o método getUpdates da Telegram Bot API. Não exponha o token em logs, links ou no repositório.
3. No repositório, em Settings > Secrets and variables > Actions, crie **TELEGRAM_TOKEN** e **TELEGRAM_CHAT_ID**.
4. A branch **bot-state** contém o state.json persistente. Em Settings > Actions > General, permita gravação de conteúdo pelo GITHUB_TOKEN (Read and write permissions), considerando eventuais regras de proteção da branch.
5. Faça merge da PR e abra Actions > Monitorar risco consultivo - Telegram. Execute primeiro no padrão dry_run=true (simulação). Para testar uma mensagem real, marque test_message=true e dry_run=false; a mensagem é explicitamente rotulada TESTE. Por fim execute com as duas opções falsas para inicializar o cursor.
6. Configure o cron-job.org conforme a seção seguinte. Enquanto o disparador externo não estiver ativo, o agendamento de contingência no GitHub continuará realizando a verificação real. A pontualidade do agendamento não é garantida.

## Agendamento principal pelo cron-job.org e backup no GitHub

**Modelo:** o cron-job.org realiza o disparo às horas UTC com minutos 00, 10, 20, 30, 40 e 50. O GitHub agenda verificações nos minutos 07, 17, 27, 37, 47 e 57, mas **não executa o monitor** quando uma execução externa recente e bem-sucedida já ocorreu. A janela de tolerância de 15 minutos permite recuperação após uma falha do disparador principal. Atrasos reais de cron-job.org e do agendador GitHub ainda são possíveis.

### Configuração do cron-job.org

Acesse sua própria conta em https://cron-job.org e crie um cronjob com os seguintes campos:

| Campo | Valor |
| --- | --- |
| Nome | `Telegram-criseclimatica - monitor principal` |
| URL | `https://api.github.com/repos/guimig/Telegram-criseclimatica/actions/workflows/monitor.yml/dispatches` |
| Método | `POST` |
| Frequência | A cada 10 minutos, nos minutos 00, 10, 20, 30, 40 e 50 |
| Cabeçalho `Accept` | `application/vnd.github+json` |
| Cabeçalho `Content-Type` | `application/json` |
| Cabeçalho `Authorization` | `Bearer SEU_TOKEN_GITHUB` |
| Cabeçalho `X-GitHub-Api-Version` | `2022-11-28` |

O corpo da requisição deve ser este JSON:

```json
{
  "ref": "main",
  "inputs": {
    "source": "cron-job.org",
    "dry_run": "false",
    "test_message": "false"
  }
}
```

**Token:** crie em GitHub > Settings > Developer settings > Personal access tokens > Fine-grained tokens. Escolha **somente** o repositório `guimig/Telegram-criseclimatica` e a permissão **Actions: Read and write**. Prefira validade limitada e configure renovação antes do vencimento. Cole o token apenas no cabeçalho privado do cronjob; **não** o coloque no URL, no corpo do JSON, no repositório ou nesta conversa. O token de Telegram permanece somente nos GitHub Secrets já configurados. O token do GitHub deve estar no cron-job.org e não precisa ser criado como novo segredo do GitHub.

Ao utilizar **Executar agora** no cron-job.org, a API do GitHub deve retornar um HTTP de sucesso e gerar uma execução na aba Actions intitulada **Telegram risco | cron-job.org**. A resposta do disparo indica aceite da requisição, **não** garante envio de mensagem ao grupo. O grupo recebe notificações quando o nível de risco muda ou quando uma situação material nova é consolidada, não a cada consulta.

### Como funciona a contingência

A rotina `scripts/check_backup.py` usa o `GITHUB_TOKEN` já fornecido pelo GitHub Actions para consultar a API de execuções do próprio workflow. Ela somente considera execuções completas, bem-sucedidas, na `main`, com identificação **Telegram risco | cron-job.org**. Disparos manuais, simulados, falhos ou antigos não desativam a contingência.

- Caso exista sucesso externo há **até 15 minutos**, o GitHub registra `should_run=false` e **pula** testes, leitura de estado, monitor e persistência.
- Se não houver sucesso externo recente, executa o monitor com os mesmos segredos e o mesmo cursor persistido da branch `bot-state`.
- Se a API de verificação falhar, a contingência executa por segurança. Isso pode causar execução redundante, mas o controle de transições evita notificações de estado repetidas.
- A serialização por `concurrency` evita que dois disparos do mesmo workflow trabalhem em paralelo. Uma falha entre envio confirmado ao Telegram e gravação do cursor ainda pode gerar duplicação, uma limitação preexistente.

O agendamento de contingência **não equivale a um serviço permanentemente em execução**: ele verifica a saúde e somente efetua a consulta meteorológica se necessário. Não desligue o workflow do GitHub, pois ele concentra tanto os disparos externos quanto o backup.

Para testar o backup sem mudar o risco real, use `tests/test_backup.py`. Para verificar o comportamento de produção, observe a etapa **Avaliar disparador principal (somente contingencia)**. A branch `bot-state` contém os episódios, os fatos notificados e as pendências; seus campos não substituem o histórico de sucesso das execuções do cron-job.org.

## Segurança, persistência e limites

- Token e chat ID ficam em GitHub Actions Secrets. Nenhuma chave deve ser inserida no código ou nos arquivos públicos.
- O cursor de nível, a memória de situações comunicadas e a fila de consolidação são armazenados na branch `bot-state`, isolada da `main`. O workflow só faz commit quando há progresso ou pendência, sem gravar dados de coleta completos.
- Se o lote enviar uma mensagem e falhar na seguinte, a Action tenta preservar o cursor já confirmado antes de encerrar com erro, reduzindo reenvios. Falhas entre a confirmação pelo Telegram e a gravação no GitHub ainda podem causar duplicação.
- **Rastreabilidade:** IDs e URLs individuais permanecem nos dados originais do Observatório. O Telegram apresenta somente um link para a página pública de Araquari e não tenta fazer o usuário abrir CAP/XML do INMET ou recursos indisponíveis.
- **Critérios materiais:** período adicional, fenômeno independente e agravamento de severidade são elegíveis; recaptura do mesmo documento, nova previsão para o mesmo fenômeno/dia e boletim apenas regional não são motivos suficientes para uma mensagem separada.
- Envio só é considerado confirmado após resposta positiva do Telegram. Uma falha entre a confirmação e o commit pode causar duplicação em vez de perda silenciosa.
- Dados atrasados, versões misturadas ou perda do episódio de referência interrompem o monitor e exigem avaliação, sem reinicialização automática.
- A memória do Observatório contém apenas amostras de estados publicados; transições não publicadas são impossíveis de recuperar.
- O bot **não substitui avisos da Defesa Civil, não emite decisões institucionais e não determina suspensão de aulas**.
- Para pausar notificações, desative o workflow pelo GitHub Actions.

## Como confirmar um envio real ao grupo

**Atenção:** o workflow **Testes do robo** apenas executa testes locais com envio simulado. Aprovação do CI não significa mensagem entregue. A versão anterior desses testes imprimia indevidamente `[ENVIADO] ... message_id=42`: isso era **fictício**.

Os testes de continuidade são executados offline em `tests/test_evidence.py`: cobrem aviso INMET para outro dia, boletim regional Epagri, previsão redundante de trovoadas, consolidação de 30 minutos, agravamento urgente, migração do estado anterior, falha e repetição. A nova classificação não é calculada pelo robô: ele apenas interpreta o nível consultivo publicado e os candidatos que efetivamente o sustentam.

Para testar o grupo de fato:

1. Acesse **Actions → Monitorar risco consultivo - Telegram → Run workflow** na branch `main`.
2. Defina **dry_run = false** e **test_message = true**. A combinação `dry_run = true` (padrão) **não envia mensagens**.
3. Abra a execução de **Monitorar risco consultivo - Telegram**, etapa **Monitorar publicacao**, e procure `[TESTE] message_id=`. Esse registro, após a chamada da API, indica que o Telegram confirmou envio ao grupo configurado.
4. Se ocorrer erro, confira os secrets `TELEGRAM_TOKEN` e `TELEGRAM_CHAT_ID`, o ID numérico **negativo** do grupo e a participação/permissão do bot. Nunca divulgue o token. Caso use tópicos, verifique o tópico geral.

O cliente agora confere no retorno da API o `chat.type` (grupo ou supergrupo) e o `chat.id` de destino, sem publicar o identificador nos logs. A primeira execução normal (`dry_run = false`, `test_message = false`) apenas inicializa o cursor sem notificar mudança retroativa.

## Testes

Python 3.11+; apenas biblioteca padrão. Execute:

- python -m unittest discover -s tests -v
- python -m compileall -q src tests
- python -m src.main --dry-run --state state.json
- python -m src.main --test-message

O arquivo state.json local precisa existir e ter schema_version=1, location_id=araquari, last_episode_at=null e last_level=null. Não precisa de credenciais para dry-run. O envio real só pode ser verificado após a configuração do grupo.


## Avisos INMET graves em municípios limítrofes (módulo independente)

Após a publicação do campo `bordering_notice_context` pelo Observatório, o monitor também poderá notificar avisos INMET oficiais de **Perigo** ou **Grande Perigo** em municípios que fazem divisa com Araquari. **Perigo Potencial, Atenção e níveis inferiores** não recebem destaque regional nem mensagem automática. Esses avisos permanecem disponíveis no bloco recolhível do INMET, quando vigentes. O bot exige concordância entre a severidade textual oficial e o respectivo grau numérico.

A mensagem indica explicitamente a abrangência oficial vizinha, o período vigente e que **Araquari não consta do aviso regional**. O robô não altera o nível consultivo, não supõe que o fenômeno já esteja ocorrendo em Araquari e mantém apenas um link para o painel.

**Deduplicação e prioridade:** avisos oficiais são consolidados por dia e fenômeno; diferentes IDs/municípios sobre o mesmo evento não geram spam. Quando uma mensagem local enviada na mesma execução já descreve o mesmo dia, fenômeno e uma gravidade igual ou maior, o bot registra o evento regional como já comunicado e não envia uma segunda mensagem. Uma mensagem local de gravidade inferior não oculta um Perigo/Grande Perigo no entorno. Uma elevação de **Perigo** para **Grande Perigo** admite nova notificação. Avisos programados para o futuro ou já encerrados não disparam mensagem como aviso em curso. Avisos recuperados durante falha da fonte continuam visíveis no painel, mas não geram comunicação automática inaugural sem reconfirmação.

**Migração segura:** o novo estado fica em `bot-state/state.json` sob `bordering_initialized` e `bordering_announcements`, independente de `announced_situations`. A primeira publicação válida cria uma linha de base silenciosa: nenhum alerta antigo será enviado como novo. Persistência ocorre após confirmação de cada mensagem. Os dados publicados mantêm a mesma identidade de versão exigida pelo bot.

**Ordem de implantação:** publicar primeiro o PR do `criseclimatica` que gera `bordering_notice_context`; conferir o campo no `dashboard.json`; só depois integrar este PR e acompanhar o primeiro disparo (`dry_run` recomendado). Não é necessário configurar outro token, webhook ou job. Os avisos gerais de mudança de risco e as notificações locais permanecem funcionando como antes.

## C08 — validade efetiva e contrato v5 (02/12/2026)

- O monitor recusa classificação determinada cuja validade terminou, mesmo com publicação HTTP recente. Não recalcula nível, não comunica normalidade por ausência e não avança cursor quando a fonte é recusada. Mantém mensagens históricas explicitamente rotuladas.
- Contrato v5: cobertura informacional independente, exige consistência de requisitos e não admite verde incompleto. Mensagem já disparada por mudança material ou nível inclui ressalva se cobertura limitada; não cria disparos adicionais pela cobertura.
- Avaliação dos drivers usa horário real de validação, preservando a hora da publicação para a consolidação/cursor. Aviso limítrofe expirado entre publicação e leitura não é disparado; não ativa aviso futuro que ainda não estava vigente na publicação. Registros sintéticos recusados; relógio dos episódios validado.
- Compatibilidade com publicação v4 válida e estado durável existente. Sem alteração de cron, grupo, chaves, política de disparo ou envio real de teste. Testar CI offline antes de merge; conferir execução normal posterior. Reversão: revert do commit.
## Transporte compacto (C07.1)

O manifesto público `latest.json` anuncia `notification_context_published`. Quando verdadeiro, o monitor consulta `notification_context.json` (limite 1 MB) em vez de transferir todo o painel e seus gráficos. O contexto contém a classificação e o contexto limítrofe sem truncagem, publicados pelo Observatório e validados contra o painel completo. O histórico de episódios permanece em `assessment_history.json`. Os três relógios de publicação precisam coincidir; todas as regras de atualidade, validade, risco e deduplicação existentes permanecem. Ausência da capacidade em publicação legada permite o painel antigo; erro de um contexto anunciado não autoriza fallback silencioso. Integrar somente após a confirmação de publicação real do [produtor](https://github.com/guimig/criseclimatica/pull/87). Nenhuma alteração de estado, grupo, frequência ou envio de teste. Reversão: revert deste commit, ou rollback do produtor para manifesto legado coerente.
