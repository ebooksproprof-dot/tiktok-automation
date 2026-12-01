# Retomada — 30/11 a 01/12/2026

**Um episódio completo está pronto para ouvir e assistir. Qualidade visual aprovada por revisão do assistente; a aprovação auditiva de Lara continua pendente.** Nenhum novo agendamento ou publicação foi realizado. O estoque publicável permanece zero enquanto essa decisão do proprietário não existir.

[Assistir e ouvir o pacote](https://ebooksproprof-dot.github.io/tiktok-automation/public/resume-publicacao.html) · [MP4](../../public/rendered/resume/fogao-frente-review.mp4) · [WAV](episode/voice.wav) · [Quadros finais](episode/contact-sheet.jpg) · [Comparação visual](visual-comparison.jpg).

## QUALIDADE

A regressão anterior veio da aceitação técnica de ilustrações procedurais como substituto de filmagens. A reprovação do proprietário, `VISUAL_STYLE_NOT_PHOTOREALISTIC`, permanece independente da voz, resolução e licença. O episódio ilustrado da Missão 15, seu roteiro, WAV e provas foram preservados e continuam proibidos de publicar.

O episódio novo é **“A frente e o painel do fogão também precisam de cuidado”**, ID `resume-fogao-frente-20261130-v1`. Usa quatro filmagens reais, com objetos, mãos, luz e movimento fotografados. São quatro fontes diferentes usadas uma vez cada, em planos de 5, 9, 7 e 9 segundos. A verificação de originalidade passou contra fila, recibos e histórico visual persistentes.

**QUALIDADE VISUAL APROVADA:** revisão pelo assistente da sequência de quadros, provas nativas e decode completo com análise de movimento. Não é uma alegação de avaliação perceptual humana. A avaliação inclui definição, física, narrativa, enquadramento, cortes e legendas. As fontes são 2160 × 3840 nativas; não foi necessário ampliar uma fonte pequena.

A primeira montagem não aprovada separava “sem” de “encharcar os comandos” em duas legendas. Foi reprovada e substituída por outro hash. A divisão agora preserva a negação junto da instrução, com teste de regressão. O registro antigo, a imagem e o MP4 local foram preservados. [Antes](caption-before.jpg) · [Depois](episode/frame-4.jpg).

A comparação com a Missão 15 é entre **episódios diferentes** e comprova a mudança de identidade visual. Não representa uma refilmagem concluída dos copos nem usa quadros estáticos como prova isolada de movimento.

## WAN 2.2

O inventário da Missão 16 contém seis clipes preservados de 576 × 1024, com cerca de 5,04 segundos cada. Todos foram recuperados por hash. Os novos slots 2 e 3 foram reprovados por material/bolhas atravessando o fundo do copo e apoio diagonal inadequado. Os slots 4 e 5 permanecem aguardando análise de definição e narrativa. As reprovações e pendências anteriores foram mantidas.

O estado agregado dos copos foi atualizado de duas para seis cenas geradas, sem declarar 30 segundos qualificados. As fontes legadas 480 × 832 continuam insuficientes. Não existe uma refilmagem completa aprovada dos copos. O fluxo de cota gratuita permanece ativo; nesta retomada não houve novas chamadas de GPU nem declaração de saldo gratuito disponível. Os horários antigos de `last_wait` não foram tratados como prova atual de cota.

## FONTES REAIS

Foi implementada a leitura limitada de páginas públicas oficiais de download do Pexels: identifica apenas o ativo principal, autor, arquivo exato e licença atual. Recomendações da página e o selo de moderação da plataforma não são aprovação editorial. Não usa API privada, credenciais de terceiros, proxies ou contorno de HTTP 403.

Foram obtidos sete arquivos para inspeção. As quatro fontes utilizadas são de **Liliana Drew**, IDs **9472829, 9462943, 9462938 e 9472816**, todas 2160 × 3840, 24000/1001 fps e 10,01 segundos. Arquivos e páginas foram vinculados por SHA-256 às provas da [Pexels License](https://www.pexels.com/license/). Uso: vídeo educativo editado com narração e legendas, sem endosso ou redistribuição do stock bruto. Os originais ficam no workspace privado em nuvem, fora dos commits públicos; as provas contêm metadados e quadros transformados.

Um clipe cujo título dizia limpeza mas mostrava recolhimento de grãos e uma filmagem horizontal que perderia a ação no recorte não foram usados. Outra cena de forno foi preservada para eventual revisão futura, sem inserção neste episódio.

A busca Pixabay foi corrigida para separar resultados recentes dos caches populares. A execução real [46536315645](https://github.com/ebooksproprof-dot/tiktok-automation/actions/runs/46536315645) obteve oito arquivos, mas as verificações de licença terminaram pendentes por timeout/orçamento de verificação e o material majoritariamente não atendia ao roteiro. Nenhum foi usado ou aprovado. Falhas de direitos continuam bloqueantes.

## VÍDEO E ÁUDIO

O MP4 final tem **30,000 s**, **1080 × 1920**, H.264/yuv420p, AAC, **30 fps constantes**, DAR 9:16, SAR 1:1, rotação zero, faststart e 8.533.314 bytes. SHA-256: `9a0556b1e17c2795fe66a5fdaeb05d3fcd7c5bf003c624437a3b691622437711`.

A concatenação das fontes 23,976 fps inicialmente falhou no validador de taxa constante. A saída agora impõe CFR depois da concatenação e no encoder. Um teste real de FFmpeg confirma 900 frames e ambas as taxas exatamente 30 fps. O primeiro arquivo reprovado não foi tratado como aprovado.

Narração: Chatterbox brasileiro já existente, mesma Lara licenciada, mesmo modelo/referência, seed 15, temperatura 0,65, CFG 0,5 e exagero 0,5. A referência continua privada; não foi colocada em commit ou artefato público. Os direitos Kyutai/Unmute e do modelo permanecem documentados na Missão 15. **Aprovação perceptual: não.**

A primeira geração do roteiro novo levou 369,72 segundos, com pico de 4.392.708 KiB, no Codex Cloud CPU. Dois trechos foram refeitos em 116,77 segundos e, depois, apenas o encerramento foi convertido em uma frase contínua. As versões e transcrições discrepantes foram preservadas em `audio-corrections/`; os WAVs brutos continuam no workspace em nuvem. Essas medidas são produção real de conteúdo, não repetição do benchmark anterior do GitHub Actions.

“Compatível” teve transcrições divergentes em dois reconhecedores; foi substituído por “indicado para o fogão”. O encerramento composto também apresentou conflito de ASR e foi reescrito. Nenhuma transcrição observada foi substituída pelo roteiro, e os critérios não foram relaxados.

Uma pausa entre duas frases de aproximadamente 0,91 s foi corrigida removendo somente 0,36 s do meio de silêncio medido abaixo de -60 dB. Foram preservadas margens de áudio e todos os WAVs de origem. Não houve nova síntese nessa correção. O WAV normalizado final tem **29,992667 s** e hash `42a12189eb1da775d7daf5eed892ebebec4cc486080bd7b5d69d441ebf030ea3`.

**Whisper small e medium concordam nas 60 palavras do WAV final.** [Transcrição e tempos observados](episode/asr.json) · [Confirmação independente](episode/asr-confirmation.json). Isso comprova correspondência textual; naturalidade, feminilidade e sotaque ainda exigem a audição do proprietário.

As legendas usam os tempos observados, preservam todas as palavras e a negação. [Simulação conservadora da interface](episode/safe-zone-4.jpg) mantém o texto fora dos botões laterais e rodapé. A simulação não é captura de uma publicação real. O decode final não detectou bordas pretas, intervalos pretos, pausas acima de 800 ms ou congelamentos acima de um segundo. [FFprobe](episode/ffprobe.json) · [Revisão](episode/video-review.json).

## AUTOMAÇÃO

Estado: **1 candidato completo aguardando aprovação vocal; 0 vídeos publicáveis deste novo fluxo; nenhum novo agendamento; nenhuma nova publicação confirmada.** Os 40 recibos públicos anteriores não são publicações desta retomada.

O Buffer confirmou canal conectado, desbloqueado, fila não pausada e publicação automática na consulta somente leitura [46536323263](https://github.com/ebooksproprof-dot/tiktok-automation/actions/runs/46536323263). O monitor posterior que falhou por estoque vazio refletiu um bloqueio real, não uma publicação bem-sucedida.

Após a decisão explícita sobre Lara, o workflow existente de aprovação aciona `Reviewed Photoreal Episode`. Ele confere novamente hashes, ASR, legendas, direitos, registro visual, originalidade e mídia; então usa a fila CAS e Releases já existentes. O publicador Buffer existente é acionado pela conclusão dessa etapa. Retentativas procuram o mesmo `origin_draft_id` e recusam alteração do hash. O histórico durável agora preserva o ID próprio do novo episódio.

A recuperação da referência exata foi integrada ao Chatterbox aprovado no GitHub Actions: usa `RUNNER_TEMP/casasem-private-voice`, modo privado, hash e licença verificados, sem upload de referência. Referência configurada incorreta continua bloqueante. Uma identidade pendente não provoca download nem ativação.

O teto de três vídeos por semana, intervalo mínimo de 48 horas e preferências 10h/18h Brasília permanecem. Não há horário reservado antes da aprovação. A frequência semanal sustentada ainda não foi comprovada; existe um episódio pronto para essa decisão e material dos copos ainda incompleto. Nenhuma cobrança ou GPU paga foi ativada.

## ENGENHARIA

**521 testes passaram**, incluindo encode real de fontes 23,976 fps para CFR, preservação de negação nas legendas, edição restrita a silêncio, recuperação privada apenas da identidade aprovada, hash/licença de fontes públicas, bloqueio do ilustrado e prevenção de escrita sem aprovação vocal. Os fixtures sintéticos dos testes não foram apresentados como material publicável.

A auditoria local real do MP4 completo passou, com publicação explicitamente falsa. A auditoria GitHub Actions e os commits finais são registrados em `delivery.json`. A aprovação humana não foi simulada nesses recibos.

Principais alterações: `chatterbox_v3.py`, `narration.py`, `caption_layout.py`, `caption_alignment.py`, `experimental81/render.py`, `pexels_public.py`, `source_license.py`, `mission15_episode_audio.py`, `prepare_photoreal_review.py`, `reviewed_episode_stage.py`, `mission15_stage.py`, `mission16_episode.json`, registros de direitos/revisão visual e workflows. A lista completa está em `modified-files.json`.

HEAD inicial recuperado: `bfffa62`. Checkpoint remoto: `checkpoint/resume-20261130-bfffa62`. A mudança inicial de busca recente foi integrada em `bcfd75b`. Commits posteriores de automação foram preservados; sem checkout destrutivo ou force push.

**Pendência para este episódio:** ouvir o pacote e aprovar ou reprovar Lara explicitamente. Essa decisão foi exigida pelo proprietário na Missão 16. Não existe autorização auditiva registrada e o novo episódio não está aprovado para publicação enquanto ela faltar.
