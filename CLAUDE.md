# CasaSemEsforço — instruções para sessões do Claude

Projeto real em operação. Não recomeçar do zero, não criar outro repositório, não
apagar inventários nem evidências. Estado verificado mais recente:
[`docs/CASASEMESFORCO_HANDOFF.md`](docs/CASASEMESFORCO_HANDOFF.md). Leia-o antes de agir.

## Negócio

Conteúdo brasileiro de dicas domésticas (limpeza, organização, cozinha, lavanderia)
para o TikTok **@.casasemesforo**, publicado via **Buffer**. Meta: produção e
publicação automáticas na nuvem (GitHub Actions), sem computador pessoal ligado,
com custo adicional **R$0**. Qualidade acima de quantidade.

## Regras que não podem ser alteradas silenciosamente

- R$0: nenhuma API paga, crédito, GPU faturável ou plano pago sem autorização explícita.
- Não contornar cotas/limites (sem trocar conta, IP, proxy ou identidade).
- Só mídia com direitos comerciais documentados e vinculados por SHA-256.
- Só visual **fotorrealista** (filmagem real licenciada ou cena Wan revisada).
  Ilustração, vetor, slide, imagem estática animada ou desenho por código são proibidos
  (`VISUAL_STYLE_NOT_PHOTOREALISTIC`). O episódio ilustrado "Copos secos" da Missão 15
  está reprovado para sempre. Se faltar material bom, produzir menos.
- Voz: Chatterbox Multilingual PT-BR com a referência **Lara** (Kyutai Unmute, CC0).
  A referência é privada: nunca commitar nem publicar. Nada de ElevenLabs.
- **Nunca registrar aprovação humana fictícia.** Lara foi aprovada pelo dono em
  01/12/2026 (pedido no chat; workflow executado em seu nome, run 46550459527). Ele
  pretende trocar de voz depois: uma nova voz exige direitos comerciais e nova aprovação
  explícita. O token `gh` age como `ebooksproprof-dot`: nunca disparar o workflow de
  aprovação de voz sem decisão escrita do dono.
- **Revisão automática autorizada pelo dono (01/12/2026)**: `automation/owner_review_policy.json`.
  Filmagem real licenciada e cenas Wan podem receber recibo fotorrealista automático
  (`method=automated_cpu_policy_review`, `human_review=false`), vinculado aos hashes da fonte
  e do MP4. Reprovações explícitas em `photoreal_reviews.json`/`editorial_decisions.json`
  sempre prevalecem; ampliação acima da definição nativa nunca é aprovada automaticamente.
  Teste de resolução ≠ avaliação visual; não chamar recibo automático de revisão humana.
- **Google Flow é a fonte principal (decisão escrita do dono, 01/12/2026)**: episódios de 4 cenas de
  8 s com narração PT-BR do Veo, entregues no Drive `casasemesforco-flow/entrada/`. A narração do
  Veo está aprovada **só** para esses episódios (`voice_identity.json > approved_sources.google_flow_veo`).
  O dono liberou a ampliação 720p→1080×1920 só para o Flow (`flow_upscale_allowed=true`) e confirmou
  o uso comercial (`commercial_use_confirmed_by_owner=true`), ambos em 02/12/2026; sem evidência oficial
  fresca no runner, o episódio fica `HELD_FLOW_RIGHTS_UNVERIFIED`. Cenas chegam como `cenaN.mp4` ou por
  `arquivo_id` (arquivos em `casasemesforco-flow/baixados/`). O pipeline de filmagem
  licenciada + Lara continua como reserva. Formato: `docs/FLOW_EPISODE_FORMAT.md`;
  credencial: `docs/FLOW_SETUP.md` (secret `GDRIVE_SERVICE_ACCOUNT_JSON`).
- Sem teto de MB nos vídeos (decisão do dono, 01/12/2026); só o piso de 100 KB contra arquivo vazio.
- Não publicar material reprovado, repetitivo, sem voz aprovada ou com hash alterado.
- Workflow verde ≠ geração ≠ aprovação ≠ agendamento ≠ publicação. Publicação só conta
  com `publicly_verified: true` em `automation/state.json`.
- Envio incerto (`SUBMISSION_UNKNOWN`) nunca é reenviado às cegas: reconciliar primeiro.
- Cadência (decisão do dono, 11/12/2026; substitui 3 em 7 dias e 48 h): **no máximo 1 publicação por dia**
  (data de Brasília), nunca duas no mesmo dia, **mínimo de 18 h** entre publicações, só 19h e 21h. É teto, não meta.
  Fonte única: `mission14_policy.MAX_PER_DAY = 1`, `MIN_SPACING = 18 h`, `allowed_slot`, `publication_day`,
  `CADENCE_ERROR = CADENCE_ONE_PER_DAY_AND_18H_SPACING_REQUIRED`.
- Horários (decisão do dono, 10/12/2026): **só 19h e 21h America/Sao_Paulo, nunca de manhã**
  (`mission14_policy.PUBLICATION_HOURS`/`is_publication_slot`; 10h/18h deixaram de valer). Valem para escolha
  de horário, remarcação após erro do Buffer, `slot_recovery` (que também move entradas nunca enviadas presas
  em horário antigo) e para todas as validações (`buffer_runner.prepare`, `require_schedule`, etc.).
  Não há mais teste "fora do horário" (`--soon` usa a próxima janela válida).
  Desde 10/12/2026 (decisão do dono) os 18 h e o limite diário contam publicações confirmadas
  (`publicly_verified: true`) **e posts já agendados no Buffer** (`mission14_policy.cadence_reservations`);
  tentativas, erros do Buffer e envios/remarcações incertos não contam. O planejador (`choose_slot`)
  também respeita os slots que já deu a episódios aprovados ainda não enviados. Continua valendo um post
  por slot. Trava física do dia (`mission14_policy.holds_its_day`): qualquer reserva que ainda possa ir ao ar,
  inclusive envio incerto (`SUBMISSION_UNKNOWN`/`RETRY_UNKNOWN`), ocupa o dia inteiro, então nunca entra um
  segundo post nesse dia (`DAILY_MAXIMUM_ONE_PUBLICATION_PER_DAY` em `buffer_runner.prepare`); erro do Buffer,
  falha e cancelamento com exclusão verificada liberam o dia. Prova do dono e teste Wan não têm mais exceção.
- Arquivados (`automation/archived_episodes.json`, decisão do dono em 10/12/2026): ficam no `queue.json`
  sem alteração, saem das pendências, nunca são publicados (`ARCHIVED_EPISODE_NEVER_PUBLISHED`).
  `release_concept` libera só o tema para um episódio novo com ID novo.
- Legendas queimadas (padrão do dono, 10/12/2026, `automation/caption_layout.py`): centralizadas, bloco na faixa
  y≈1150–1400 (nunca no meio nem sobre a ação), Poppins Bold branca ~60 px (alternativas: Montserrat Bold,
  Inter ExtraBold), contorno preto 5 px a 85 % + sombra só para baixo 4 px a 45 %, **sem caixa ou faixa sólida**,
  no máximo 2 linhas de ~30 caracteres, ~77 px entre linhas, quebra por sentido. Só durante a fala.
  Vale do próximo episódio em diante; nada publicado é remontado nem republicado.
- Sem segredos em logs, commits, relatórios ou respostas. Sem force push.

## Arquitetura (pasta `automation/`)

| Etapa | Módulos principais |
|---|---|
| Temas/roteiro | `editorial_topics.py`, `editorial_drafts.py`, `editorial_policy.py`, `content_catalog.py` |
| Fontes licenciadas | `media_acquisition.py`, `media_providers.py`, `pexels_public.py`, `source_license.py`, `media_rights.py` |
| Geração Wan 2.2 (gratuita) | `experimental81/wan16.py` (+ `wan16_inventory.json`), legado `wan104*` |
| Política visual | `photoreal_policy.py`, `photoreal_reviews.json`, `editorial_decisions.json`, `visual_library.py` |
| Voz | `chatterbox_v3.py`, `chatterbox_worker.py`, `voice_identity.json`, `voice_candidates.json`, `voice_approval.py` |
| Conferência de fala | `audio_review.py`, `asr_confirmation.py` (faster-whisper small/medium) |
| Montagem | `experimental81/render.py`, `render_daily.py`, `caption_layout.py`, `caption_alignment.py`, `media_quality.py` |
| Contrato de saída | `mission14_policy.require_output` (voz aprovada + recibo fotorrealista + 30 s) |
| Episódio revisado → fila | `reviewed_episode_stage.py`, `mission15_stage.register_output` |
| **Google Flow (principal)** | `flow_ingest.py` (orquestra), `flow_drive.py`, `flow_episode.py`, `flow_validate.py`, `flow_asr.py`, `flow_assemble.py`, `flow_rights.py`, inventário `flow_inventory.json` |
| Produção automática (reserva) | `autonomous_production.py`, `stock_runner.py`, `video_stock.py` |
| Publicação | `buffer_runner.py` (rota ativa), `buffer_retry.py` (erro do Buffer → remarca o mesmo post, limite de tentativas), `buffer_quota.py`, `publish_watch.py`, `tiktok_runner.py` (comum/legado) |
| Estado durável (CAS via API GitHub) | `queue.json`, `state.json`, `production_state.json`, `video_stock.json`, `cloud_lease.py`, `persist_main.py` |
| Monitoramento | `operational_health.py` → `operational_health.json`, `operational_audit.py`, `notify_failure.py` |

Workflows (`.github/workflows/`): `flow-ingest.yml` (Flow, a cada 3 h), `casasemesforco-daily.yml` (produção de reserva),
`video-stock.yml` (monitor de estoque), `tiktok-online-runner.yml` (Buffer), `publish-watch.yml` (a cada 20 min acorda o runner quando há envio/remarcação/verificação devida),
`acquire-media.yml` (Pixabay/Wikimedia/Pexels), `mission16-wan.yml` (1 cena Wan/execução),
`mission15-approve-identity.yml` (aprovação de voz pelo dono) →
`reviewed-photoreal-episode.yml` (revalida e enfileira) → `tiktok-online-runner.yml`.
Os bots fazem commits frequentes em `main` ("Checkpoint durable video inventory");
evite editar arquivos de estado à mão em branches de longa duração.

## Comandos

```bash
python -m unittest discover -s automation/tests -v          # suíte completa; só integrar com saída 0
cd automation && python reviewed_episode_stage.py \
  --pack resume-20261130-evidence/episode --audit-only      # auditoria somente leitura do fogão
cd automation && python operational_health.py               # recalcula operational_health.json (escreve!)
```

Requisitos locais: Python 3.12+, ffmpeg/ffprobe, Pillow, numpy. Não há torch localmente;
Chatterbox/Whisper rodam no Actions.

## Como retomar uma sessão interrompida

1. `git fetch origin main` e compare o HEAD com o registrado no handoff.
2. Leia `docs/CASASEMESFORCO_HANDOFF.md`, depois `automation/operational_health.json`
   (`active_incidents`) e `automation/voice_identity.json` (`status`).
3. Rode a suíte de testes e a auditoria somente leitura do fogão.
4. Consulte execuções recentes: `gh api "repos/ebooksproprof-dot/tiktok-automation/actions/runs?per_page=40"`.
5. Atualize o handoff com fatos verificados (não copie números antigos sem conferir).
