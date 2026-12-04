# Formato de entrega dos episódios do Google Flow

O agente no Chrome entrega cada episódio em:

```
Google Drive > casasemesforco-flow/entrada/casasem-AAAA-MM-DD-<tema>/
    episodio.txt                (obrigatório)
    cena1.mp4 ... cena4.mp4     (opcional: ou o arquivo na pasta, ou o arquivo_id no episodio.txt)
Google Drive > casasemesforco-flow/baixados/   (downloads do Chrome, sincronizados pelo Drive para computador)
```

**Entrega por `arquivo_id` (desde 04/12/2026).** O agente não consegue renomear nem enviar
arquivos do computador. Os downloads do Chrome vão para `casasemesforco-flow/baixados`, que o
Google Drive para computador sincroniza; o agente registra em cada bloco de cena o ID do
arquivo no Drive. A automação baixa a cena direto por esse ID (sem copiar dentro do Drive),
calcula o SHA-256 e, depois de processar, move o arquivo de `baixados/` para dentro da pasta do
episódio, que segue para `processados/` ou `reprovados/`. Nada é apagado.

- Nome da pasta: `casasem-` + data + `-` + tema em minúsculas, sem acentos nem espaços
  (ex.: `casasem-2026-12-02-esponja-seca`). Fora desse padrão, o episódio é reprovado.
- Cenas em **9:16 (vertical)**, com fala em PT-BR, cerca de 8 s cada.
- O episódio só é processado quando o `episodio.txt` tem `status: completo` e as 4 cenas
  estão na pasta. Até lá ele fica em `entrada/`, sem alteração.

## `episodio.txt` (formato canônico)

```
status: completo
tema: Esponja seca mais rápido
modelo: Veo 3.1 Fast
data: 2026-12-02
legenda_tiktok: Esponja seca é esponja cuidada! Veja como deixar a sua sempre pronta.
hashtags: #CasaSemEsforco #Limpeza #Cozinha

## Cena 1
prompt: (prompt usado no Flow para a cena 1)
fala: Sua esponja fica molhada o dia todo?
arquivo_id: 1AbCdEfGhIjKlMnOpQrStUvWxYz   (ID do arquivo em baixados/; dispensável se cena1.mp4 estiver na pasta)

## Cena 2
prompt: ...
fala: Torça bem depois do uso, sem pressa.

## Cena 3
prompt: ...
fala: Deixe num suporte que escorra a água.

## Cena 4
prompt: ...
fala: Assim ela seca mais rápido e dura mais.
```

O leitor (`automation/flow_episode.py`) também aceita:
- maiúsculas e acentos nas chaves (`Legenda TikTok`, `Narração`, `Modelo`);
- `narracao`, `roteiro` ou `texto` no lugar de `fala`;
- chaves por cena (`cena3_fala: ...`, `cena3_arquivo_id: ...`) em vez de blocos;
- `arquivo_id`, `arquivo id` ou `file_id` para o ID do arquivo da cena;
- valores que continuam na linha seguinte;
- seções extras como `## Registro` com chaves próprias (`creditos_inicio`, `observacoes`...):
  ficam em `extras` e nunca entram na fala.

O episódio está pronto quando `status: completo` e as 4 cenas existem, cada uma como
`cenaN.mp4` na pasta **ou** como `arquivo_id` válido (vídeo existente dentro de
`casasemesforco-flow`). Se algum `arquivo_id` não existir, não for vídeo ou estiver fora da
pasta, o episódio fica `AWAITING_FILES` com o motivo por cena, sem reprovação.

Campos obrigatórios: `status`, `tema`, `modelo`, `data`, `legenda_tiktok`, `hashtags`
(1 a 5) e a `fala` das 4 cenas. Faltando algum, o episódio vai para `reprovados/` com o
motivo `EPISODIO_TXT_INCOMPLETO:<campos>`.

A `fala` de cada cena precisa ser exatamente o texto que o Veo deve narrar: ela é comparada
com a transcrição automática (Whisper) e vira a legenda queimada no vídeo.

## Resultados e motivos

| Estado | Onde fica | Significado |
|---|---|---|
| `QUEUED` | `processados/` | Validado, montado em 30 s e na fila do Buffer. Publicação confirmada depois (`publicly_verified`). |
| `REJECTED` | `reprovados/` | Motivo na descrição da pasta e em `automation/flow_inventory.json`. |
| `HELD_UPSCALE_DECISION` | `entrada/` | Só se `flow_upscale_allowed` voltar a `false` (liberado pelo dono desde 02/12/2026). |
| `HELD_FLOW_RIGHTS_UNVERIFIED` | `entrada/` | Evidência oficial ausente/antiga ou sem base comercial (o dono confirmou o uso comercial em 02/12/2026). |
| `AWAITING_FILES` / `AWAITING_COMPLETE` | `entrada/` | Faltam arquivos ou o status não é `completo`. |

Motivos comuns de reprovação por cena: `CENA_SEM_AUDIO`, `CENA_NAO_VERTICAL`,
`CENA_DURACAO_FORA_DE_8S`, `CENA_FPS_BAIXO`, `SOURCE_FROZEN_OR_UNDECODABLE`,
`TEXTO_NA_IMAGEM`, `IDIOMA_NAO_PTBR`, `FALA_DIVERGE_DO_ROTEIRO`, `FALA_CORTADA_NO_FIM`,
`FALA_CORTADA_NO_INICIO`, `FALA_AUSENTE`; e do episódio: `ORIGINALIDADE:<motivo>`,
`FLOW_NAO_CABE_EM_30S_SEM_CORTAR_FALA`, `FLOW_CURTO_DEMAIS_SEM_REPETIR_CENAS`.
Nada no Drive é apagado.
