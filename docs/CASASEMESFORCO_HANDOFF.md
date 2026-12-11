# CasaSemEsforço — transferência operacional

Atualizado em **11/12/2026** (seção 1.1); início em **01/12/2026** (sessão Claude Code, branch `claude/casasemesforco-handoff-5rh67i`).
Só fatos verificados nesta data. Reconfira antes de repetir qualquer número.

## 0. Atualização — 01/12/2026, depois do handoff inicial

- PR #5 integrado em `main` (`93f3412`).
- **Lara aprovada pelo dono** (decisão no chat: "Aprova Lara, depois vou procurar outra voz,
  mas no momento usaremos ela"). Workflow executado em seu nome: run 46550459527, commit
  `11e16fd`. Recibo em `automation/voice_identity.json`.
- **Fogão PUBLICADO e verificado**: `casasem-2026-12-01-1`, Buffer `6b0e1dcdec6227c37e11b2f2`,
  enviado 01/12/2026 13:05 UTC; https://www.tiktok.com/@.casasemesforo/video/7714320496191343892 ;
  `publicly_verified=true` (reprodução pública de 30,16 s + legenda), confirmado no run 46673131540.
  Total de publicações verificadas: 41.
- **Dono autorizou revisão automática** para filmagem real e cenas Wan (sem revisão humana
  por vídeo): `automation/owner_review_policy.json`; implementação em `photoreal_policy.py`
  (`automated_source_receipt`, `automated_video_receipt`, recorte central de fontes 4K largas)
  e `autonomous_production.py`. Isso substitui as opções da §3 abaixo.
- Rota Wan: o recibo automático existe, mas cenas 576×1024 ainda não passam sem uma comparação
  de ampliação, e não há montador automático de cenas Wan em episódios. Próximo trabalho.
- Oferta de fontes: o Pexels (vertical 4K) exige o secret gratuito `PEXELS_API_KEY`; a ordem
  padrão agora é `pexels,pixabay,wikimedia`.
- Bloqueios da produção automática encontrados em execuções reais e corrigidos (PRs #7–#9):
  1. `acquire-media.yml` rodava em push de qualquer branch e `persist_main.py` empurrava `HEAD:main`
     (agora só `main`).
  2. Termos do Pixabay: a renovação semanal expira a partir do runner (~90 s por candidato);
     os últimos termos verificados valem até 30 dias, com marcação, e a renovação é tentada
     uma vez por processo. A verificação por ativo na API não mudou.
  3. Fontes 1920×1080 eram baixadas só para falhar no recorte; agora são puladas pela geometria.
     Fontes 4K largas usam o recorte central 9:16 sem ampliação, após o recibo automático.
  4. Nenhum roteiro do catálogo cabia em 30 s com Lara (~2 palavras/s). 37 tópicos disponíveis
     foram reescritos (56–64 palavras, `script_format=30s-lara-v1`, original em
     `legacy_script_lines`); `fits_30s` evita síntese inútil.
- Cadência: depois do fogão (01/12 10h), o próximo horário permitido é 03/12 10h BRT
  (48 h); no máximo 3 em 7 dias móveis.
- Verificação de 01/12 11h45 BRT (PRs #11 e #12):
  5. A conferência exata do Whisper reprovou a narração de 30 s e o código marcava as **fontes**
     como `REJECTED` para sempre (4 fontes 4K perdidas), repetindo a mesma síntese determinística.
     Agora o **roteiro** é retido (`production_state.json` → `script_holds`, com as divergências),
     a fonte volta a ser elegível, falhas de ferramenta viram retentativa e há no máximo 4 sínteses
     por execução. O log mostra `ASR_MISMATCHES`.
  6. A verificação pública exigia a 1ª frase da narração na legenda; episódios revisados têm legenda
     própria. Agora aceita também o início da legenda postada (vinculada pelo hash da mídia).
- **Primeiro vídeo 100% automático** (PRs #13–#17): `casasem-2026-12-03-1`, "Você puxa o livro pela
  parte de cima?", 29,97 s, fontes Pixabay 4K (Sang_Soi 139801/139803, recorte central), Whisper
  small+medium exatos, recibo `auto-b608021ab4cec751` (`human_review=false`), SHA `b608021a…`.
  Agendado no Buffer `6b0ef0fa2a649b4aa973d74a` para **03/12 10h BRT**. Não publicado ainda.
  Defeitos vistos na inspeção do assistente: (a) gancho com "parte□" (quebra de linha desenhada
  como glifo; corrigido no PR #16 para os próximos vídeos); (b) a filmagem mostra uma pessoa lendo
  à mesa, não a retirada de livros da estante: a combinação semântica só exige "livros" na cena.
  Decisão de manter ou cancelar este post foi pedida ao dono.
- Ajustes de roteiro para a voz Lara: Whisper small ouve "Salve"→"solve"; ambos ouviram
  "lombada"→"bombada", "segure"→"segura"; medium suprime "a" em "para a". Encerramentos
  "Salve…" trocados por frases declarativas (`script_format=30s-lara-v2`); teste de regressão.
- Falha de processo do assistente: o PR #16 foi integrado com um teste desatualizado (suíte falhando)
  por ~3 min; corrigido no PR #17. Um run de reposição (46687915895) pegou essa janela e falha nos
  testes sem produzir. Integrar só depois de `unittest` com código de saída 0.
- **Crons do GitHub atrasam horas** (produção das 06:20 UTC rodou 08:58; verificações das
  13:17/14:17 UTC não rodaram até 15h). Confirmações podem exigir `workflow_dispatch` manual
  com `confirm_post_id` (somente leitura).

## 1.1 Cadência: 1 publicação por dia e mínimo de 18 h (11/12/2026, decisão do dono)

- Decisão escrita do dono no chat: "1 publicação por dia, nunca duas no mesmo dia (data de Brasília), mínimo de
  18 h entre publicações, só 19h e 21h. Substitui a regra antiga de 3 em 7 dias e 48 h." Continua contando
  publicações confirmadas e posts agendados no Buffer; tentativas, erros e envios incertos não contam.
- Fonte única: `mission14_policy.MAX_PER_DAY = 1`, `MIN_SPACING = 18 h`, `publication_day`, `allowed_slot`
  (≥18 h de toda reserva contada e nenhuma reserva contada no mesmo dia de Brasília), `CADENCE_ERROR =
  CADENCE_ONE_PER_DAY_AND_18H_SPACING_REQUIRED`. `MAX_WEEKLY` deixou de existir.
- Trava física do dia, `holds_its_day`: toda reserva que ainda pode ir ao ar ocupa o dia, inclusive
  `SUBMISSION_UNKNOWN`/`RETRY_UNKNOWN` (não contam para os 18 h, mas impedem um segundo post no mesmo dia, para
  nunca sair dois num dia se o envio incerto tiver dado certo). Erro do Buffer, `FAILED`, `BLOCKED_BUFFER*`,
  `buffer_status` error/deleted e cancelamento com exclusão verificada liberam o dia. Prova do dono e teste Wan
  perderam a exceção que tinham ao limite diário.
- Aplicado em: `choose_slot`, `buffer_retry` (via `choose_slot` + `require_schedule`), `slot_recovery`,
  `buffer_runner.prepare` (`DAILY_MAXIMUM_ONE_PUBLICATION_PER_DAY`), `require_schedule`, `batch_approval`
  (`DAILY_PUBLICATION_ALREADY_RESERVED`), `render_daily` (`future_slot` pula dias ocupados;
  `planned_reserve_slots` gera uma reserva por dia, 19h), `video_stock.schedule`, `review_batch44`,
  `stage_requested_proofs`, `mission91_proof`, `daily_coverage` (`quality_first_max_1_per_day_min_18h_spacing`).
- Não mexido: `casasem-2026-12-11-1` (micro-ondas com limão), agendado no Buffer para 11/12 19:00 BRT
  (post `6b1c13335bf857259f131fec`). Depois dele, o próximo horário possível é 12/12 19h.
- Testes: `tests/test_daily_cadence.py` (novo) e os testes antigos de 48 h / 3 em 7 / 2 por dia reescritos
  para a regra nova.
- Estado verificado em `main` a0c89bd (11/12): 43 publicações com `publicly_verified=true`; estoque pronto = 1
  (o post de hoje); incidentes ativos `STOCK_BELOW_TARGET`, `PRODUCTION_SOURCE_HOLDS`,
  `NO_APPROVED_PRODUCTION_OUTPUT` (Daily Video Creation #313–315 saem com código 2, `NO_VALID_OUTPUT`, por
  falta de fonte utilizável). Sem episódio pronto para 12/12 em diante até o Flow voltar a entregar.
- Pendente: o texto da tarefa agendada de produção no Flow (`trig_011nJcC1CRea1MJQHtxszoVH`) não foi trocado:
  o arquivo `texto-tarefa-producao-flow.txt` não está no repositório nem no Drive, e a tarefa está presa ao
  computador do dono (mudança de prompt exige aprovação numa conversa do Cowork nesse computador).

## 1.0 Horários de publicação: 19h e 21h de Brasília (10/12/2026, decisão do dono)

- Motivo: 19h–21h é a janela de maior engajamento no Brasil; o dono quer sair da manhã. Nunca publicar de manhã.
- Fonte única: `mission14_policy.PUBLICATION_HOURS = (19, 21)`, `is_publication_slot`, `slot_number`
  (`casasem-AAAA-MM-DD-1` = 19h, `-2` = 21h). `LEGACY_PUBLICATION_HOURS = (10, 18)` só serve para ler o histórico.
- Trocado em: `autonomous_production.choose_slot` (o `--soon` não cria mais horário avulso), `buffer_retry`
  (remarcação após erro e adoção de remarcação feita no Buffer), `slot_recovery` (horário perdido e, agora,
  entrada nunca enviada presa fora da janela → `OFF_WINDOW_SLOT_MOVED_BEFORE_ANY_PROVIDER_WRITE`),
  `buffer_runner.prepare` e `require_schedule` (recusam `PUBLICATION_SLOT_MUST_BE_19H_OR_21H_SAO_PAULO`),
  `render_daily`, `video_stock`, `stock_publish`, `batch_approval`, `review_batch44`, `stage_requested_proofs`,
  `mission91_proof`, `daily_coverage`, `confirm_near_due`, `symphony.json`.
- Crons: runner prepara às 18:07/20:07 BRT e verifica às 19:17/20:17/21:17/22:17; `video-stock` confere às
  19:37/21:37; produção de reserva às 03:20/08:20/16:20/22:20 BRT.
- Cadência na época: ≤3 em 7 dias móveis, ≥48 h, um post por slot, ≤2 por dia (substituída em 11/12, ver 1.1).
- Estado conferido na troca: nenhum post futuro agendado no Buffer nem na fila (estoque zero), então nada foi
  remarcado. Registros antigos às 10h/18h continuam como histórico.
- Teste: `tests/test_publication_windows.py` (nenhum horário de manhã é escolhido; 19h e 21h são as únicas janelas).

## 0.9 Novo padrão de legenda queimada (10/12/2026, pedido do dono)

- Motivo: no `casasem-2026-12-08-2` a legenda ficava no meio da tela e sobre a ação. Cada linha tinha uma caixa preta
  de largura diferente, e uma quebra cortava a ideia ("Deixe ferver cinco / minutos, espere").
- `caption_layout.py` (`REVISION = 'lower-band-v2'`), usado pelo Flow (`flow_assemble`) e pela reserva
  (`experimental81/render.py`, `render_daily`, `caption_alignment`):
  - centralizado, com linhas no topo em y=1204/1281 (2 linhas) ou y=1243 (1 linha); com contorno e sombra fica em
    y 1204–1351, dentro da faixa 1150–1400;
  - Poppins Bold 4.004 em `automation/fonts/` (OFL 1.1, sha256 conferido na carga); alternativas Montserrat Bold e
    Inter ExtraBold;
  - branca, 60 px (56/52 só se a linha passar de 900 px de largura); `borderw=5` preto@0.85, `shadowy=4` preto@0.45,
    `box=0`;
  - 2 linhas, ~30 caracteres (limite duro 32 só se couber na largura), 77 px entre linhas.
- Quebra por sentido. Cada bloco é uma frase inteira; se ela não couber em 2 linhas, vira cláusulas inteiras, cortadas
  na pontuação, antes de conjunção ou, em último caso, antes de locução preposicional/relativa ou do predicado.
  Linha e bloco nunca terminam em numeral, artigo, preposição, conjunção ou negação. Texto sem divisão possível falha
  fechado. Todas as frases de roteiro do repositório passam (teste).
- Exibição só durante a fala (tempos da narração); trechos sem narração ficam limpos.
- Nenhum vídeo publicado foi remontado nem republicado (decisão do dono). Vale do próximo episódio em diante.
- Testes: `tests/test_caption_style.py`, que confere pixels de um quadro renderizado pelo ffmpeg: faixa, centralização,
  ausência de caixa, 2 linhas, nenhuma frase truncada e tela limpa fora da fala.
- Acompanhamento (PR #38, merge 8b189ef): o `validation-v51.yml` #8 falhou porque `narration.synthesize` ainda dividia
  a legenda com o `textwrap` antigo (2 linhas unidas por `\n`). Agora divide com `caption_layout.chunks`, o que também
  vale para `render_daily` e `chatterbox_worker`. No #9 os vídeos A e B foram montados (`REAL_PROOF_READY`) e os 688
  testes passaram. A etapa `save_validation_v51.py` parou na trava intencional da release de provas (no máximo 30
  arquivos / 240 MB, `Validation release cumulative budget reached`). É um workflow somente de prova; a trava não foi
  alterada. Para usá-lo de novo, o dono precisa decidir: apagar provas antigas da release ou aceitar que ele fique
  parado.

## 0.8 Pendências da varredura (10/12/2026, pedido do dono)

- Estado conferido: `casasem-2026-12-08-2` saiu em 09/12 18:00 e está `PUBLISH_COMPLETE`, `publicly_verified: true`.
1. **Rótulos do relatório (`readiness.py`)**: cada pendente aparece em `pending_states` com o estado real.
   - `ARCHIVED`: vai para a lista `archived`, com o motivo.
   - `EDITORIALLY_REJECTED_*`: vai para a lista `rejected` e não é bloqueio.
   - `AWAITING_...`: só esse é bloqueio (`EDITORIAL_REVIEW_REQUIRED`/`POST_ROUTE_NOT_ASSIGNED`).
   - Testes: `tests/test_archive_and_readiness.py`.
2. **Cadência sem brecha**: `mission14_policy.cadence_reservations` conta as publicações verificadas e os posts que o
   Buffer tem como `scheduled`/`sending`/`sent` (com `buffer_post_id`). Não contam `SUBMISSION_UNKNOWN`,
   `RETRY_UNKNOWN`, `BUFFER_ERROR`, `FAILED`, `CANCELLED_EDITORIAL`, `BLOCKED_BUFFER_*`, `buffer_status=error|deleted`.
   `choose_slot` soma os slots já dados a episódios aprovados da fila ainda não enviados. Assim, três episódios prontos
   de uma vez ficam a ≥48 h e ≤3/7 dias mesmo depois de todos irem ao ar.
   Testes: `test_publication_timing.CadenceCountsPublicationsAndBufferSchedules` (inclui os três prontos de uma vez).
   Limite conhecido: um `BLOCKED_SCHEDULE_MISMATCH` conta no horário local registrado, não no horário remoto do Buffer.
3. **Seis episódios de outubro arquivados** em `automation/archived_episodes.json`: motivo por ID, preso ao sha256 do MP4.
   O `queue.json` fica intacto. Eles saem do relatório e do estoque, não recebem slot e `buffer_runner.prepare` os
   recusa. O tema de `casasem-2026-10-17-1` (`sem-misturas`) foi liberado: não conta mais como usado nem como
   histórico editorial. Um episódio novo no Flow precisa de roteiro próprio, porque o portão editorial continua igual.
   Copiar o roteiro antigo repete "guarde na embalagem original", já coberto pelo publicado `casasem-2026-11-08-1`.
   Um roteiro centrado em "não misture produtos" passa.

## 0.7 Varredura de falhas (09/12/2026, pedido do dono)

Corrigido (cada item tem teste de regressão):
1. **Mutação de remarcação = `editPost(input: EditPostInput!): PostActionPayload!`** (referência oficial do Buffer
   indicada pelo dono). Substitui `updatePost`/`UpdatePostInput`. Argumentos inalterados. Teste:
   `test_buffer_errors.test_reschedule_mutation_is_edit_post_with_edit_post_input`.
2. **Cadência conta só publicações efetivas**: `mission14_policy.effective_publications` (só `publicly_verified is True`;
   instante = `sent_at` ou horário agendado). Usado por `require_schedule` e por `choose_slot`. Tentativas,
   `SCHEDULED`, `SUBMISSION_UNKNOWN`, `BUFFER_ERROR`, `RETRY_UNKNOWN`, `FAILED` e enviado-não-verificado não contam.
   Mantidos (regras distintas, não alteradas): um post por slot e no máximo 2 por dia.
   **Risco aberto ao dono**: um post agendado não conta até ser verificado. Com estoque, `choose_slot` pode marcar
   dois posts no mesmo dia (10h e 18h) ou em dias seguidos, e o runner envia ao Buffer até 52 h antes. Se todos
   saírem, as publicações efetivas podem ficar a menos de 48 h umas das outras ou passar de 3 em 7 dias. Testes:
   `test_publication_timing.CadenceCountsOnlyEffectivePublications`.
3. **Incidente ativo com `resolved_at`**: `operational_health.reconcile` gravava `resolved_at` ao resolver e, quando o
   código voltava, só mudava `active` para true. Agora a reabertura move a resolução para `resolution_history` e grava
   `reopened_at`. O arquivo atual se corrige na próxima execução (não editado à mão). `NO_APPROVED_PRODUCTION_OUTPUT`
   continua ativo de verdade: `production_state.last_run.status = NO_VALID_OUTPUT`. Teste: `tests/test_health_reopen.py`.
4. **`casasem-2026-10-21-1` "Schedule must be 5 minutes to 52 hours"**: não era o post real, que foi publicado e
   verificado em 21/10 (`PUBLISH_COMPLETE`, `publicly_verified: true`, link no TikTok). O aviso vinha de um teste
   (`test_buffer_recovery`) que usava esse ID como fixture. A suíte roda dentro do runner, e o `::warning::` impresso
   virava anotação em toda execução. A fixture agora é sintética (`casasem-2099-01-01-9`), e a saída é capturada e
   conferida no próprio teste. O outro aviso recorrente ("1 due videos lack approval") também vinha da etapa de testes
   (`test_safety`) e foi corrigido igual. `tests/test_no_annotation_leaks.py` impede novos vazamentos.
   Nada foi reagendado nem marcado como expirado: não havia post real para isso.
5. **Actions em Node 20**: `checkout@v5`, `setup-python@v6`, `upload-artifact@v6`, `download-artifact@v7`, `cache@v5`
   (todas `node24`). Teste: `tests/test_workflow_actions.py` (rejeita majors antigos).

Diagnóstico sem correção (decisão do dono): seis episódios de outubro, ver relatório da sessão de 09/12. Nenhum tem
caminho de recuperação do MP4 atual, porque nenhum cumpre `require_output`: voz Faber/Kokoro não aprovada, 17–21 s
em vez de 30 s e nenhum recibo fotorrealista. Cinco já têm reprovação editorial explícita.
`readiness.py` os lista como `EDITORIAL_REVIEW_REQUIRED, POST_ROUTE_NOT_ASSIGNED` porque não filtra `EDITORIALLY_REJECTED_*`.
Isso é um defeito de rótulo e não foi alterado.

## 0.6 Erro do Buffer em `casasem-2026-12-08-2` — tratamento automático (09/12/2026)

- Fato: o Buffer terminou o post `6b1879b9d03b47c28315427d` com status `error` ("The media for this post hit some
  delays while processing..."). Nada saiu no TikTok. `state.json` ficou `SCHEDULED` porque ninguém leu o Buffer depois
  das 10:00: o vigia agendado rodou uma vez em 17 h. O dono remarcou o mesmo post à mão para 09/12 18:00 BRT.
- `buffer_retry.py` + `buffer_runner.py`:
  1. `error` lido do Buffer vira `BUFFER_ERROR`, com `buffer_error` (mensagem), contagem e histórico.
     Antes virava `FAILED`, sem mensagem.
  2. Reagendamento **no mesmo post do Buffer** (`editPost`, nunca `createPost`) para o próximo slot de `choose_slot`
     (10h/18h, ≤3/7 dias, ≥48 h), com no máximo `MAX_RETRIES=2` remarcações. Depois disso, o status vira
     `BLOCKED_BUFFER_ERROR_RETRIES_EXHAUSTED` com o motivo. A intenção `RETRY_UNKNOWN` é gravada antes da escrita
     e reconciliada pelo ID.
  3. `prepare` recusa um segundo post para o mesmo episódio (mesmo `sha256` ou `script_sha256`) com
     `BUFFER_POST_ALREADY_EXISTS_FOR_EPISODE`.
  4. Remarcação feita no próprio Buffer é adotada só se for um slot preferido futuro que passe na cadência.
     Ela é registrada em `schedule_history` e conta como uma tentativa. Fora disso, continua
     `BLOCKED_SCHEDULE_MISMATCH` com `schedule_mismatch_reason`.
- **Mutação de remarcação (referência oficial do Buffer, indicada pelo dono em 09/12)**:
  `editPost(input: EditPostInput!): PostActionPayload!`. Não existem `updatePost`, `updatePostSchedule`,
  `UpdatePostInput` nem `PostUpdateInput` (corrige a nota anterior, que usava `updatePost`). O runner envia
  `{id, mode: "customScheduled", dueAt}` (ISO 8601 com offset) pelo cliente autenticado existente
  (`buffer_runner.Client`), seleciona só `__typename` e decide pelo **re-read** do post: precisa voltar
  `scheduled` no `dueAt` novo. Documento recusado na validação → `BLOCKED_BUFFER_RESCHEDULE_REJECTED`.
  O campo `error { message }` foi confirmado na execução #1168 (`buffer_api_capabilities.post_error_message=true`).
  O campo `error` continua com a mensagem antiga depois de remarcado; o que vale é `status`.
- Acompanhamento: `publish_watch.py` espera dentro do próprio job até o próximo momento relevante (slot + 10 min,
  releitura a cada 30 min, no máximo 5 h por espera) e redispara a si mesmo. O runner dispara o vigia ao terminar,
  e o cron fica só como partida de reserva.
- `daily_coverage` passa a usar o horário de `state.json` para posts já entregues ao provedor (o runner #1168 acusou
  10:00 "não enviado" pelo horário antigo da fila).
- Testes: `tests/test_buffer_errors.py`.

## 0.5 Publicação perdida de 08/12 18:00 — causas e correções (08/12/2026)

- **Cadência**: `mission14_policy.require_schedule` (chamado em `buffer_runner.submit`) contava como reserva o
  `casasem-2026-12-08-1` substituído, no mesmo horário 18:00 do substituto `casasem-2026-12-08-2`, então o espaçamento
  era 0 h e o runner #1158 falhou com `MISSION14_48H_SPACING_AND_WEEKLY_LIMIT_REQUIRED`. Agora a validação ignora
  entradas `is_superseded` (nunca recebidas pelo provedor), como runner, cobertura e `choose_slot` já faziam. A regra
  em si (≤3/7 dias, ≥48 h) não mudou; um ID substituído que esteja em `state.json` continua contando.
- **Gatilho**: os crons do runner chegam com horas de atraso ou nem rodam (08/12: nada entre 16:06 e 18:00 BRT).
  Novo `publish-watch.yml` (a cada 20 min, só stdlib, sem segredos de publicação) roda `publish_watch.py`, que
  dispara `tiktok-online-runner.yml` apenas quando há post dentro da janela de envio (5 min..52 h antes do slot), slot
  perdido antes de qualquer envio (o runner remarca via `slot_recovery`) ou verificação pública pendente após o horário.
  Não dispara se o runner estiver na fila/rodando ou tiver começado há <25 min. O Buffer recebe `dueAt=scheduled_at`
  (sempre 10h/18h BRT via `choose_slot`); nada é publicado atrasado.
- Testes: `tests/test_publication_timing.py`.

## 0.4 Recibo editorial do Flow, substituição e reagendamento — 08/12/2026 (pedido do dono, "opção 2")

- **Recibo editorial automático (PR #28)**: `flow_review.py`. A ingestão emite `flow_editorial_review`
  (`method=automated_flow_editorial_checks`, `human_review=false`, vinculado ao SHA do MP4 e das 4 cenas) e
  `editorial_approved=true` só se recibo fotorrealista, direitos `VERIFIED`, fala das 4 cenas, legendas/enquadramento
  e técnica passarem. `require_flow_output` revalida a cada envio; reprovações explícitas em
  `photoreal_reviews.json`/`editorial_decisions.json` prevalecem.
- **Substituição (`flow_supersede.py`)**: um post nunca enviado (ausente de `state.json`) pode ser marcado
  `EDITORIALLY_REJECTED_SUPERSEDED` (`approved=false`, `consented_at=null`, valores anteriores preservados em
  `previous_*`); recusa qualquer post que o provedor já tenha (inclusive `SUBMISSION_UNKNOWN`). O registro do
  inventário vira `SUPERSEDED` com `superseded_history`. Runner, prontidão, cobertura e históricos editorial/visual
  ignoram o post substituído; `choose_slot` libera o horário e nunca reutiliza o ID. Execução: `flow-ingest.yml`
  com `supersede_post_id` + `supersede_reason` (workflow_dispatch).
- **Reprocessamento**: pasta com registro `SUPERSEDED` que volte a `entrada/` é processada do zero (novo download,
  validação, recibos, novo ID); a tentativa anterior fica em `superseded_history`. Registro `QUEUED` nunca é reaberto.
- **Reagendamento permanente (`slot_recovery.py`)**: no `tiktok-online-runner.yml`, depois do lease e antes da
  publicação, post aprovado, publicável e nunca enviado cujo horário passou (margem 30 min) vai para o próximo slot de
  `choose_slot` (≤3/7 dias, ≥48 h, 10h/18h BRT). Registra `original_scheduled_at` e `schedule_recovery`; espelha em
  `production_state.json` e `flow_inventory.json`. Post bloqueado pelo contrato de saída não é movido.
  Simulação: `cd automation && python slot_recovery.py --dry-run`.
- Caso real: `casasem-2026-12-08-1` (pasta `casasem-2026-12-08-panela-queimada-v2`) foi enfileirado sem recibo e
  nunca chegou ao Buffer (ausente de `state.json` em 08/12 17:17 UTC). Testes: `tests/test_supersede_and_slots.py`.

## 0.3 Flow 100% automático — 04/12/2026 (decisões escritas do dono em 02/12, reafirmadas em 03/12)

- `owner_review_policy.json > google_flow`: `commercial_use_confirmed_by_owner=true`,
  `flow_upscale_allowed=true`, publicação automática autorizada (data e origem registradas).
- Entrega por `arquivo_id`: downloads do Chrome vão para `casasemesforco-flow/baixados`
  (`10l4_Th7X6XwHnsKksFJymGVEZD6TvJkk`); `flow_ingest.resolve_scenes` aceita `cenaN.mp4` ou
  `arquivo_id` (vídeo existente sob `casasemesforco-flow`), baixa por ID sem copiar no Drive e, ao
  final, move os arquivos para a pasta do episódio. Nada é apagado.
- Correção do leitor a partir do `episodio.txt` real da panela: a seção `## Registro` era colada na
  fala da cena 4 (o Whisper reprovaria). Agora títulos não-cena encerram o bloco e chaves
  `snake_case` desconhecidas vão para `extras`.
- Estado em 04/12: `entrada/casasem-2026-12-02-panela-queimada` com `status: incompleto` e sem
  `arquivo_id`; `baixados/` vazia. O episódio segue sozinho quando o agente gravar os IDs e
  marcar `status: completo`.

## 0.2 Verificação de 03/12/2026 (fatos verificados)

- **Livros publicado e verificado**: `casasem-2026-12-03-1`, enviado 13:05:45 UTC,
  https://www.tiktok.com/@.casasemesforo/video/7715062903161834758 , `publicly_verified=true`
  (confirmado pelo runner às 13:34 UTC). Total verificado: **42**. O dono não pediu cancelamento.
- **Flow**: o dono configurou o acesso ao Drive; o run 46917167630 (02/12 15:52 UTC) terminou `OK`
  com `entrada/` vazia. Nenhum episódio do Flow processado ainda. Direitos continuam `UNVERIFIED`
  (falta base de uso comercial; decisão do dono).
- **Regressão encontrada e corrigida (PRs #23–#24)**: desde 01/12 01:15 UTC todas as execuções da
  aquisição falhavam na etapa de testes (`No module named 'PIL'`), então a aquisição nunca rodava.
  O workflow agora instala Pillow; a instalação ficou resistente a espelhos lentos do Ubuntu
  (um run estourou 15 min no apt). Run 47131718200: testes OK, busca real feita, resultado
  legítimo `NO_NEW_REVIEWABLE_MEDIA` (Pixabay/Wikimedia sem material novo adequado; Pexels sem chave).
- Produção de reserva: execuções de 02–03/12 terminaram `NO_VALID_OUTPUT` sem candidatos viáveis
  (fontes adequadas esgotadas). Estoque pronto: 0 vídeos novos. Próxima publicação depende de
  episódios do Flow (com direitos e resolução liberados) ou de novas fontes (Pexels).

## 0.1 Google Flow como fonte principal — 01/12/2026 (Prompt B do dono)

Decisões escritas do dono no chat: episódios do Google Flow (Veo, plano gratuito, gerados por um
agente no Chrome) são a fonte principal; 4 cenas de 8 s com narração PT-BR do Veo; essa narração
está aprovada como voz do canal **para os episódios do Flow** (Lara continua no pipeline atual);
formato de saída inalterado; sem teto de MB (PR #19).

Implementado (`automation/flow_*.py`, workflow `flow-ingest.yml`, testes `tests/test_flow.py`):
- Drive por conta de serviço (secret `GDRIVE_SERVICE_ACCOUNT_JSON`), lista `entrada/`, processa só
  `status: completo` com 4 cenas, move para `processados/`/`reprovados/` com o motivo; nunca apaga.
- Validação automática por cena (SHA-256, resolução, fps, duração, áudio, congelamento, OCR leve
  com tesseract, Whisper com detecção de idioma e comparação com a fala do roteiro), originalidade
  pela política editorial existente, direitos (`flow_rights.json`, coletado no runner).
- Montagem: corta só trechos sem fala até 30 s, −14 LUFS, legendas do roteiro sincronizadas pela
  transcrição; recibo automático `flow_generated` (`human_review=false`); contrato
  `mission14_policy.require_flow_output`; fila/Release/Buffer existentes; runner acionado ao final.

Fatos verificados nesta data:
- A pasta `casasemesforco-flow` **não existe** no Drive da conta conectada; nenhum episódio real
  foi entregue ainda. A credencial do Drive ainda não existe nos Secrets.
- Páginas oficiais do Google (labs.google, support.google.com, policies.google.com) não abrem a
  partir da sessão do Claude; a busca confirmou só que o Google "won't claim ownership" do conteúdo
  gerado e que toda saída do Flow tem SynthID. Uso comercial no plano gratuito e marca d'água
  visível **não confirmados**: o runner coleta as páginas e, sem afirmação oficial nem confirmação
  do dono, os episódios ficam `HELD_FLOW_RIGHTS_UNVERIFIED`.
- Resolução do plano gratuito não confirmada (fontes indicam 720p); `flow_upscale_allowed=false`.
- Run 46714463836 (01/12 18:31 UTC): workflow do Flow completo; `FLOW_DRIVE_CREDENTIAL_MISSING`.
  Evidência oficial coletada no runner (`flow_rights.json`, sha `62188dc4…`): a ajuda do Flow responde
  à pergunta sobre uso comercial apenas com "The Terms of Service govern how these tools may be used
  ... Google won't claim ownership over that content" — sem afirmação explícita de uso comercial.
  Estado: `UNVERIFIED` (falta `commercial_use_basis`). Só o dono pode confirmar
  (`google_flow.commercial_use_confirmed_by_owner`).
- PRs #19 (sem teto de MB), #20 (pipeline do Flow), #21 (Chrome da imagem no ubuntu 26.04).

## 1. Ponto de partida verificado

- `main` HEAD: `89c7046ee8423f374dd223501f9967c836f8cf58` (01/12/2026 00:15 UTC, commit de bot
  "Checkpoint durable video inventory"). Commits históricos citados no briefing
  (`ffd63f4`, `9d258ad`, `32f9263`, `72003c5`) são anteriores e foram preservados.
- Suíte: `python -m unittest discover -s automation/tests` → **521 OK** antes das mudanças,
  **533 OK** depois (12 testes novos em `automation/tests/test_handoff_continuity.py`).
- Esta sessão não fez nenhuma chamada de GPU, Buffer, Release ou publicação, e não
  escreveu em `main`.

## 2. Estado de cada frente

### Voz Lara — `PENDING_PERCEPTUAL_REVIEW`
- `automation/voice_identity.json`: `status=PENDING_PERCEPTUAL_REVIEW`,
  `perceptual_review_approved=false`, direitos comerciais documentados (Kyutai Unmute / CC0).
- Hash da referência privada: `8fea595097a2281149a9bbc1287d2b387bab562442afb9a537cafdf11c902fbf`.
- Amostra de escuta vinculada por hash: `automation/mission15-evidence/unmute-lara.wav`.
- **É o bloqueio que trava tudo**: `mission14_policy.require_output` recusa qualquer saída
  enquanto a voz não estiver aprovada; o Daily sai com `CHATTERBOX_FEMALE_REFERENCE_AND_REVIEW_PENDING`.

### Episódio do fogão — candidato completo, aguardando só a voz
`resume-fogao-frente-20261130-v1`, "A frente e o painel do fogão também precisam de cuidado".
Verificado em 01/12/2026:
- MP4 `public/rendered/resume/fogao-frente-review.mp4` existe; SHA-256
  `9a0556b1e17c2795fe66a5fdaeb05d3fcd7c5bf003c624437a3b691622437711` confere.
- WAV `automation/resume-20261130-evidence/episode/voice.wav` SHA
  `42a12189eb1da775d7daf5eed892ebebec4cc486080bd7b5d69d441ebf030ea3` confere com manifesto e ASR.
- `reviewed_episode_stage.py --audit-only` → `AUDIO_VISUAL_AUDIT_PASSED_NOT_PUBLICATION_APPROVAL`
  (30,0 s; ASR small+medium concordam; legendas; direitos das 4 fontes Pexels de Liliana Drew;
  recibo fotorrealista `resume-fogao-frente-9a0556b1e17c2795`, método
  `assistant_sequence_review_with_decoded_motion`, `human_review=false`).
- Nunca enfileirado nem enviado: o SHA não aparece em `queue.json` nem em `state.json`.
- Simulação **apenas em memória** (voz aprovada falsa, armazenamento falso, nada gravado):
  o estágio enfileira e `buffer_runner.prepare` aceita o post. O caminho pós-aprovação funciona.

### Wan 2.2 (Missão 16, episódio dos copos)
- `experimental81/wan16_inventory.json`: 6 cenas 576×1024 × 5,04 s, todas recuperadas por
  SHA a partir das Releases `ai30-drafts-2026-W48/W49`.
- Revisões em `photoreal_reviews.json`: **0 aprovadas**, 4 reprovadas (slots 1, 2, 3 e 4),
  2 pendentes (slot 0: reatribuição narrativa; slot 5: comparação de ampliação 1,875× e
  narrativa — candidata apenas à frase "observe a borda").
- Revisão desta sessão (slots 4 e 5): `automation/handoff-20261201-evidence/`.
- `mission16-wan.yml` gera ~1 cena por execução (slot 5 em 30/11 22:57 UTC); o plano tem 8
  tomadas, depois aguarda revisão. O episódio dos copos continua
  `WAITING_QUALIFIED_PHOTOREALISTIC_SCENES` com 0 s qualificados: **não é viável a curto prazo**.

### Estoque e publicações
- Estoque publicável: **0** (`video_stock.json` sem itens; nenhum post aprovado futuro na fila).
- Publicações públicas verificadas: **40**. Última: **21/11/2026 10h BRT**,
  https://www.tiktok.com/@.casasemesforo/video/7710609832583105812 (`casasem-2026-11-21-1`).
- 6 reservas `CANCELLED_EDITORIAL` (removidas no Buffer). `sandbox-test-001` é um teste
  privado `SELF_ONLY` de 06/10/2026 pela API direta: nunca será público e não conta entre as 40.

### Workflows (execuções de 30/11–01/12)
| Workflow | Resultado | Causa verificada |
|---|---|---|
| Daily Video Creation | falha (exit 2) | bloqueio legítimo: voz pendente |
| Persistent Video Stock | falha | estoque vazio; alerta correto, não é publicação |
| Official media acquisition | falha | `NO_NEW_REVIEWABLE_MEDIA`; `PEXELS_API_KEY` vazio; filtros de contexto Pixabay rejeitam quase tudo |
| Mission16 Wan | sucesso | 1 cena nova por execução, dentro da cota gratuita |
| TikTok Online Runner | sucesso | nada elegível → 0 chamadas de envio |
| Reviewed Photoreal Episode | sucesso (audit_only) | nada escrito |

## 3. Restrição estrutural principal (decisão do proprietário)

Depois da aprovação de Lara, o pipeline automático **ainda não consegue abastecer o estoque
sozinho**: `autonomous_production.py` exige `photoreal_policy.require_source` (recibo
aprovado para cada fonte) e, ao enfileirar, `require_output` exige o recibo final atrelado ao
hash do MP4 recém-renderizado. Esses recibos só existem após revisão humana ou do assistente.
Opções (nenhuma implementada sem decisão do dono):
1. **Sessões periódicas de revisão** (ex.: semanal): o pipeline renderiza candidatos e
   publica folhas de quadros; o assistente/dono registra os recibos; `reviewed_episode_stage`
   enfileira. Mantém a política atual; exige uma intervenção curta por lote.
2. **Método automático rotulado** (modelo de visão gratuito em CPU), registrado como
   automático, nunca como humano. Exige o dono aceitar esse método para o recibo fotorrealista.

## 4. Alterações desta sessão

- `reviewed_episode_stage.py`: agenda com antecedência mínima de 2 h (`HANDOFF_LEAD`) para o
  publicador não perder o horário; se um episódio na fila **nunca enviado** (ausente de
  `state.json`) tiver o horário perdido, move apenas o horário (mesmo ID, mídia e URL), com
  `schedule_recovery`. Qualquer recibo de provedor bloqueia a mudança.
- `mission15_stage.register_output`: espelha essa remarcação em `production_state.json`
  somente enquanto `QUEUED` e não verificado.
- `operational_health.py` (versão 13): incidente `OWNER_VOICE_APPROVAL_PENDING` nomeando os
  vídeos completos bloqueados; contagem das cenas Wan16 por estado de revisão e espera de cota;
  testes privados `SELF_ONLY` listados em `private_integration_tests` em vez de reconciliação
  pública permanente (envios por provedor continuam exigindo reconciliação).
- `media_acquisition.py`: registra `skipped_semantic_nomination` (antes os descartes da
  triagem semântica eram invisíveis).
- `photoreal_reviews.json`: revisões das cenas Wan 4 (reprovada) e 5 (pendente).

## 5. Próximos passos

1. **Proprietário**: ouvir Lara e decidir (ver §6). Com aprovação: workflow de aprovação →
   `Reviewed Photoreal Episode` → `TikTok Online Runner` agenda o fogão no Buffer.
   Depois confirmar `publicly_verified` em `state.json` antes de falar em publicação.
2. Integrar as correções desta branch em `main` (de preferência antes da aprovação).
3. Escolher a opção da §3 para tornar a reposição contínua.
4. Próximo episódio: preferir temas com filmagem real 4K vertical já licenciável
   (o fogão provou o fluxo: 4 fontes Pexels 2160×3840 → 30 s). Revisar as duas fontes
   Pixabay 1920×1080 pendentes (`064fa2…`, `6afed1…`) antes de baixar mais.
5. Opcional, gratuito: criar chave da API Pexels e salvar como secret `PEXELS_API_KEY`.

## 6. Pendências exclusivas do proprietário

- Aprovação auditiva de Lara: Actions → "CasaSemEsforco Mission15 owner voice approval" →
  marcar a caixa e informar o hash `8fea595097a2281149a9bbc1287d2b387bab562442afb9a537cafdf11c902fbf`.
  Pacote de escuta: https://ebooksproprof-dot.github.io/tiktok-automation/public/resume-publicacao.html
- Merge do PR desta sessão.
- Decisão sobre a §3.
- (Opcional) secret `PEXELS_API_KEY`.
