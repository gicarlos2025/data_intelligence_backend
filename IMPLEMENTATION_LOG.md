# Registro de implementação

| Identificador | Data | Entrega |
| --- | --- | --- |
| DI-BE-000 | 29/11/2026 | Fundação técnica e procedimento demonstrativo |
| DI-BE-002 | 07/12/2026 | Planos e franquias: reserva atômica, janela móvel e devolução |
| DI-BE-001 | 06/12/2026 | Identidade e segurança: OIDC, sessões revogáveis, CSRF e auditoria |

O registro detalhado contém o inventário de arquivos, decisões, dependências, comandos, resultados, evidências, problemas, limitações e proposta de continuidade. [DI-BE-000](docs/implementations/DI-BE-000.md)

## Integração do procedimento estrutural com o frontend

- O callback de identidade retorna para `/entrar`. O script de demonstração e a suíte de integração enviam o token CSRF nas operações autenticadas de escrita.
- `ruff check` e `ruff format --check` passaram. `DI_DB_TESTS=1 pytest -m 'not integration'` passou com 36 testes usando PostgreSQL local isolado.
- `DI_INTEGRATION=1 pytest -m integration -k 'test_api_worker_persists_each_expected_result or test_other_tenant_and_new_session'` passou com quatro testes. A API e o worker executaram no host com PostgreSQL e Redis em contêineres locais.
- O Chromium executou o fluxo real de login sintético, análise, leitura do resultado persistido e logout via proxy Vite. O Google real ainda requer configuração e validação com credenciais autorizadas.

## Fase 03 · Ingestão segura

- A migração `0005_uploads` adiciona lotes e arquivos isolados por empresa, usuário e sessão. A API recebe multipart, limita os bytes pelo plano, valida os formatos e grava o lote de forma atômica e idempotente. O OpenAPI foi atualizado com as rotas de consulta e exclusão.
- `ruff check`, `ruff format --check` e `mypy` passaram. `DI_DB_TESTS=1 pytest -m 'not integration'` passou com 50 testes, incluindo limite exato, leitura interrompida, conteúdo ativo, concorrência e isolamento.
- `DI_INTEGRATION=1 pytest -m integration` passou com 8 testes em um projeto Compose isolado, incluindo upload, consulta e exclusão pelo Caddy. A primeira sondagem do worker excedeu o prazo anterior de 6 segundos. A sondagem direta respondeu em 6,05 segundos, e o prazo externo do Compose passou para 15 segundos.
- O Compose local na porta 8186 recebeu a migração e passou nas sondagens. Login, upload, consulta e exclusão foram verificados pelo Vite local na porta 5173 com a conta sintética B.
- XLSX, CSV, TSV e TXT delimitado foram validados. O reconhecimento estrutural de uploads e a retenção automática seguem nas fases 04 e 16.

## Fase 04 · Reconhecimento estrutural

- A consulta de estrutura reaproveita a validação de codificação da ingestão. Em XLSX, percorre abas de dados em modo somente leitura. Em texto, detecta o delimitador e permite confirmá-lo na consulta.
- O contrato inclui posições absolutas, endereço A1, visibilidade das abas, cabeçalho candidato e uma prévia limitada. A separação de regiões usa linhas e colunas vazias. Cabeçalhos ambíguos preservam a primeira linha na prévia para revisão.
- A migração `0006_upload_structure` concede leitura do conteúdo à role da API sob RLS. O reconhecimento ocorre sob demanda e mantém a franquia de análises disponível. O contrato está em `docs/api/openapi.json`.
- `ruff check`, `ruff format --check` e `mypy` passaram. `DI_DB_TESTS=1 pytest -m 'not integration'` passou com 59 testes no PostgreSQL isolado. `DI_INTEGRATION=1 pytest -m integration` passou com 8 testes pelo Caddy e incluiu envio, reconhecimento e exclusão de XLSX, com comparação da franquia antes e depois.
- O Compose local na porta 8186 recebeu a migração e passou nas sondagens. Um lote descartável na conta sintética B confirmou `A4:D8` com cabeçalho na linha 4 para `protocolos_deslocado.xlsx` e `A1:D4` para `financeiro_regional.csv`. A conferência da franquia e a exclusão do lote também passaram.
- A próxima etapa do roadmap é semântica e normalização. Tabelas encostadas podem aparecer na mesma região. As prévias de texto preservam os valores do arquivo para revisão.
