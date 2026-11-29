# DI-BE-000 · Fundação técnica

**Data** 29/11/2026  
**Objetivo** Construir e verificar a fundação executável do backend para o MVP 1.0.

## Entrega

A API FastAPI publica contrato OpenAPI, endpoints de saúde e um fluxo demonstrativo REST. A identidade sintética determina tenant, usuário, workspace e sessão. O PostgreSQL guarda as execuções e aplica RLS conforme a role operacional. Redis e Celery encaminham o procedimento Python, com início, conclusão e duração registrados. O catálogo versionado habilita o Básico e mantém o Plus comercialmente desabilitado.

## Estrutura e arquivos

```text
data-intelligence-backend/
├── backend/
│   ├── app/             API, módulos, contratos, infraestrutura, analytics e worker
│   ├── migrations/      Identidade, RLS e execuções analíticas
│   ├── tests/           Suítes unitária e de integração
│   └── uv.lock          Resolução reprodutível das dependências
├── fixtures/            Três arquivos sintéticos
├── infrastructure/     Bootstrap PostgreSQL, Caddy e modo híbrido
├── scripts/            Geração de fixtures e execução da demonstração
├── docs/               Arquitetura, API, produto, evidências e operação
├── .github/workflows/   Verificações de CI
└── compose.yaml
```

O inventário enumera os arquivos criados nesta entrega. O projeto começa em um repositório Git separado. Os arquivos de código preexistentes do frontend permaneceram intactos. [Inventário](../evidencias/arquivos.txt)

## Decisões arquiteturais

- Usar monólito modular com API e workers independentes e portas tipadas para adaptações futuras.
- Usar roles distintas, RLS transacional com FORCE, relações compostas por tenant e escopo de sessão para resultados do Básico.
- Persistir o estado em PostgreSQL, publicar após o commit e usar chave de idempotência por sessão. O worker usa lock por execução.
- Configurar locale por amostra e versionar o procedimento. O perfil registra SHA-256 e linha do cabeçalho.

As justificativas e consequências constam das [ADRs](../adr/).

## Dependências principais

| Componente | Versão verificada |
| --- | --- |
| Python e uv | 3.12.14 e 0.13.9 |
| FastAPI, Pydantic e Uvicorn | 0.165.0, 2.14.4 e 0.55.0 |
| SQLAlchemy, Alembic e Psycopg | 2.0.58, 1.20.1 e 3.3.9 |
| PostgreSQL, Redis, Celery e Caddy | 17.10, 7.4.9, 5.7.0 e 2.11.4 |
| Pandas e openpyxl | 2.3.3 e 3.1.5 |
| OpenTelemetry SDK | 1.45.2 |
| Pytest, Ruff e Mypy | 9.2.0, 0.17.6 e 1.20.2 |

O lock contém as versões e os hashes das dependências Python. As imagens-base estão fixadas por digest.

## Comandos

```sh
docker compose build api
docker compose up --no-build -d --wait
docker compose run --rm migrate alembic upgrade head
cd backend
uv sync --locked
uv run --locked ruff check app tests migrations ../scripts
uv run --locked ruff format --check app tests migrations ../scripts
uv run --locked mypy
DI_INTEGRATION=1 uv run --locked pytest
uv run --locked python ../scripts/smoke.py
```

A opção de bootstrap TLS para BuildKit e os comandos do modo híbrido executado estão no [guia de operação local](../operations/LOCAL.md).

## Resultados reais e evidências

| Verificação | Resultado observado |
| --- | --- |
| Ruff | Lint aprovado, 42 arquivos formatados |
| Mypy | 34 arquivos de aplicação sem inconsistências |
| Pytest | 18 testes aprovados, 11 unitários e 7 de integração |
| Alembic | Duas migrações aplicadas, revisão `0002_analysis_jobs` no head |
| Imagem Docker | Imagem construída. O contêiner executou o OpenAPI e as três amostras com UID 10001 e sem rede. |
| Saúde | PostgreSQL e Redis acessíveis através da API atrás do Caddy |
| Tenant e sessão | Controle de acesso nas rotas de análise e prova direta com a role operacional |
| Idempotência | Seis requisições simultâneas reutilizaram a mesma execução |

| Amostra | Estado | Cabeçalho | Registros | Colunas | Vazios |
| --- | --- | --- | --- | --- | --- |
| Estoque regular | Concluída | 1 | 3 | 4 | 1 |
| Protocolos com preâmbulo | Concluída | 4 | 4 | 4 | 3 |
| Financeiro regional | Concluída | 1 | 3 | 4 | 2 |

As respostas reais preservam os três perfis completos e os tempos registrados pelo worker. [Execuções](../evidencias/execucoes.json) · [Pytest](../evidencias/pytest.xml) · [PostgreSQL](../evidencias/postgres.json) · [Saúde](../evidencias/health-ready.json) · [Imagem Docker](../evidencias/imagem.json) · [OpenAPI](../api/openapi.json)

## Problemas encontrados e correções

- O driver VFS atingiu o limite de disco ao criar contêineres da aplicação. A aceitação de ponta a ponta foi executada com PostgreSQL e Redis em contêineres e FastAPI, Celery e Caddy no host. A API foi alcançada pelo proxy e os testes exercitaram os mesmos serviços de dados.
- A CA do proxy Cloud não estava na imagem-base. O build passou com a CA já confiável do host montada como segredo do BuildKit, com verificação TLS ativa.
- O modo de arquivo criado no workspace impediu a leitura inicial do bootstrap por PostgreSQL. A permissão foi ajustada e a criação das roles passou sob o usuário postgres. A cópia de código e fixtures no Dockerfile configura leitura para a conta operacional.
- A execução de testes via script Pytest precisava do diretório do projeto para imports. O caminho foi fixado na configuração da suíte.

## Limitações e pendências

A execução simultânea de todos os contêineres do Compose padrão ficou pendente de validação em um host com mais espaço Docker. O workflow de CI foi configurado. A execução registrada aqui foi local.

Este procedimento usa catálogo fixo de arquivos sintéticos, uma região por amostra, cabeçalho escolhido nas primeiras 20 linhas e configuração regional explícita. A configuração comercial de franquias e preços aguarda as fases previstas. OAuth, revogação persistente, ingestão de arquivos de clientes, retenção programada e pagamentos seguem o roadmap.

## Lições e continuidade

Teste permissões com as contas efetivas de runtime. Verifique estado persistente e fila em separado e preserve uma alternativa de integração quando o armazenamento de contêiner for limitado. Os resultados do procedimento devem ser cotejados com as contagens esperadas calculadas previamente.

A proposta de continuidade é integrar Google OIDC, provisionar contas de forma idempotente e implementar sessões auditáveis e revogáveis com testes para duas empresas. A Fase 01 aguarda a autorização do fundador. [Roadmap](../../ROADMAP.md)
