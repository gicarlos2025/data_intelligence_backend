# Contratos REST

A fonte executável é `GET /openapi.json`, com documentação navegável em `/docs`. A [captura do contrato verificado](openapi.json) acompanha esta entrega. Todos os recursos de produto têm prefixo `/api/v1`.

| Método e caminho | Contrato |
| --- | --- |
| `GET /health/live` | Valida o processo HTTP. |
| `GET /health/ready` | Valida a relação de execuções no PostgreSQL e ping no Redis. Retorna 503 se uma dependência não estiver acessível. |
| `GET /api/v1/status` | Versão, fase, ambiente e versão do catálogo comercial. |
| `GET /api/v1/plans` | Básico e Plus. O campo `available` identifica a habilitação. |
| `POST /api/v1/dev/session` | Recebe `profile` sintético e define cookies de sessão e CSRF em desenvolvimento. |
| `GET /api/v1/auth/session` | Perfil, tenant, workspace e papel autorizados. `/api/v1/me` também expõe esse contrato. |
| `GET /api/v1/usage` | Uso, limites e próxima liberação da franquia. |
| `POST /api/v1/auth/logout` | Remove o cookie de demonstração. |
| `GET /api/v1/procedures` | Lista o procedimento demonstrativo e suas amostras. |
| `GET /api/v1/procedures/{id}` | Definição e versão do procedimento. |
| `GET /api/v1/procedures/{id}/schema` | JSON Schema da solicitação. |
| `POST /api/v1/analyses` | Cria ou reutiliza execução. Requer cookie e cabeçalho `Idempotency-Key`. Retorna 202 e Location. |
| `GET /api/v1/analyses/{id}` | Estado, duração e identificador do resultado quando disponível. |
| `POST /api/v1/analyses/{id}/cancel` | Cancela enquanto estiver em fila. |
| `GET /api/v1/analyses/{id}/results` | Perfil de estrutura, estatística, posição e metadados de origem. |
| `POST /api/v1/uploads` | Valida e grava um lote multipart. Partes repetidas `files`, com 1 a 16 arquivos, cookie de sessão e cabeçalhos `Idempotency-Key` e `X-CSRF-Token`. Retorna 201 e `Location`. |
| `GET /api/v1/uploads/{id}` | Retorna o tamanho total e os metadados do lote na ordem do envio. |
| `GET /api/v1/uploads/{id}/files/{file_id}/structure` | Reconhece a estrutura de um arquivo do lote. Retorna abas, regiões, cabeçalhos candidatos e prévias. Aceita `delimiter` opcional em arquivos de texto. |
| `DELETE /api/v1/uploads/{id}` | Exclui o lote e o seu conteúdo. Requer `X-CSRF-Token` e retorna 204. |

```json
{"procedureId": "structural-profile", "fixtureKey": "regional"}
```

A API retorna `queued`, `processing`, `completed`, `failed` ou `cancelled`. Erros de produto têm `code`, `message` e `requestId`. Recursos fora do contexto retornam `ANALYSIS_NOT_FOUND`, inclusive ao cancelar. Reusar a chave para parâmetros diferentes retorna `IDEMPOTENCY_CONFLICT`. Uma falha transitória de publicação retorna `QUEUE_UNAVAILABLE` e pede a mesma chave para a retomada.

## Integração com o frontend existente

O frontend em modo HTTP executa as amostras do procedimento estrutural com esta API. Envie o valor do cookie `di_csrf` no cabeçalho `X-CSRF-Token` nas operações de escrita autenticadas. O callback do Google retorna à página `/entrar` da origem configurada em `FRONTEND_URL`.

## Ingestão segura

O endpoint de ingestão recebe XLSX, CSV, TSV e TXT delimitado. Para texto, aceita UTF-8, UTF-16 com BOM e Windows-1252. XLS e XLSM ficam fora da lista de formatos aceitos nesta etapa.

O limite publicado em `/usage` vale para a soma dos arquivos de um lote. O Básico permite 2.000.000 bytes. Um lote rejeitado não grava arquivos nem consome franquia de análise. Cada resposta contém `id`, `totalBytes` e `files`. Cada arquivo retorna `id`, `name`, `bytes`, `format` e `sha256`. A API disponibiliza metadados ao titular da sessão, enquanto o conteúdo fica no banco. Repetir o lote com a mesma chave retorna os mesmos identificadores. Reutilizar a chave com conteúdo, nomes ou ordem diferentes retorna 409 enquanto o lote existir.

Erros de formato usam 415, limites do plano usam 413 e lote truncado usa 400. Arquivos vazios ou inválidos e XLSX bloqueados por conteúdo ativo retornam 422. Lotes de outra empresa, usuário ou sessão retornam 404.

## Reconhecimento estrutural

Consulte a estrutura usando o ID do lote e o ID do arquivo devolvidos pela ingestão. A consulta é autenticada, usa a sessão de origem e mantém o arquivo e a franquia de análises sem alterações. Uma resposta `ready` contém regiões encontradas. `empty` indica ausência de células preenchidas na janela inspecionada. Arquivos fora do lote ou da sessão retornam 404. Conteúdo cuja estrutura não pode ser lida retorna 422.

- XLSX informa as abas de dados e sua visibilidade. Arquivos delimitados informam codificação e delimitador. TSV usa tabulação e CSV/TXT comparam vírgula, ponto e vírgula, tabulação e barra vertical. Em caso de empate, o serviço retorna um aviso e aceita a escolha explícita no parâmetro `delimiter`.
- Uma região informa o endereço A1, os limites de linha e coluna, as letras das colunas e um cabeçalho candidato. `suggested` indica rótulos textuais distintos com evidência de dados logo abaixo. `ambiguous` sinaliza uma sugestão que exige revisão e `missing` indica ausência de sugestão. Linhas e colunas vazias separam regiões. Tabelas sem separadores podem aparecer na mesma região.
- A prévia contém até cinco registros com posições absolutas. Em texto delimitado, a posição é a do registro lógico, inclusive quando um valor entre aspas ocupa mais de uma linha física. A prévia começa depois de um cabeçalho sugerido e inclui a primeira linha da região quando o cabeçalho é ambíguo ou ausente. `previewTruncated` sinaliza linhas omitidas ou valores e rótulos encurtados a 160 caracteres.
- A inspeção cobre até 16 abas, 1.000 linhas e 64 colunas por aba e retorna até 12 regiões por aba. Excedentes detectados são indicados em `warnings`. Valores de texto delimitado permanecem como texto. Datas XLSX aparecem em ISO, e a próxima fase trata semântica e normalização.
