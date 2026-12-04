# Configuração do acesso ao Google Drive (uma vez, gratuito)

A automação lê o Drive com uma **conta de serviço** do Google Cloud. Não é preciso cartão de
crédito: projeto, Google Drive API e conta de serviço são gratuitos. Nunca cole a chave no chat.

1. Acesse https://console.cloud.google.com/ com a conta Google do canal e crie um projeto
   (ex.: `casasemesforco-flow`).
2. Em **APIs e serviços > Biblioteca**, ative a **Google Drive API**.
3. Em **IAM e administrador > Contas de serviço**, crie uma conta (ex.: `casasem-flow-reader`).
   Não precisa conceder papéis no projeto.
4. Abra a conta criada > **Chaves > Adicionar chave > Criar nova chave > JSON**. O arquivo é baixado.
5. No GitHub: repositório `tiktok-automation` > **Settings > Secrets and variables > Actions >
   New repository secret**. Nome: `GDRIVE_SERVICE_ACCOUNT_JSON`. Valor: o conteúdo inteiro do
   arquivo JSON. Depois apague o arquivo do computador.
6. No Google Drive, crie a pasta `casasemesforco-flow` com as subpastas `entrada`, `processados`
   e `reprovados`.
7. Compartilhe a pasta `casasemesforco-flow` com o e-mail da conta de serviço
   (termina em `@<projeto>.iam.gserviceaccount.com`) como **Editor**, sem notificar.
8. (Opcional) Em **Settings > Secrets and variables > Actions > Variables**, crie
   `FLOW_DRIVE_FOLDER_ID` com o ID da pasta `casasemesforco-flow` (o trecho final da URL da pasta).

Depois disso, rode o workflow **CasaSemEsforco Flow Episode Ingest** (Actions > Run workflow)
ou aguarde o próximo horário (a cada 3 h). O resumo da execução mostra o estado de cada episódio.

## O que a conta de serviço faz

- Lista `entrada/`, baixa `episodio.txt` e `cena1..4.mp4`.
- Move a pasta do episódio para `processados/` ou `reprovados/` e escreve o motivo na
  descrição da pasta. Se o Drive recusar a movimentação, o motivo fica na descrição e no
  inventário do repositório (`automation/flow_inventory.json`), e o episódio não é reprocessado.
- Não apaga nem manda arquivos para a lixeira.

## Pasta `baixados/` (entrega por `arquivo_id`)

1. Crie `casasemesforco-flow/baixados` (já existe: ID `10l4_Th7X6XwHnsKksFJymGVEZD6TvJkk`).
2. No computador, o **Google Drive para computador** sincroniza essa pasta; no Chrome, defina a
   pasta de downloads para ela (Configurações > Downloads > Local).
3. O agente registra `arquivo_id: <ID>` em cada cena do `episodio.txt`. A conta de serviço já é
   Editor de `casasemesforco-flow` inteira, então enxerga os arquivos de `baixados/`.

## Decisões do dono registradas

- `flow_upscale_allowed=true` (02/12/2026, reafirmado em 03/12): 720p do Flow é ampliado para 1080×1920.
- `commercial_use_confirmed_by_owner=true` (02/12/2026, reafirmado em 03/12), depois da resposta oficial
  do Google ("Google won't claim ownership"). A evidência oficial continua sendo coletada no runner.
