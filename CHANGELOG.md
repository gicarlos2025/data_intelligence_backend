# Changelog

## Fase 04 · Reconhecimento estrutural

- A consulta de estrutura reconhece abas, regiões tabulares, cabeçalhos candidatos e colunas de arquivos enviados, com coordenadas e prévia limitada.
- CSV, TSV e TXT informam codificação e delimitador. XLSX informa a visibilidade das abas.
- A migração `0006_upload_structure` habilita leitura sob o RLS do upload. A consulta calcula a estrutura sob demanda e não reserva franquia.

## Fase 03 · Ingestão segura

- `POST /api/v1/uploads` recebe lotes XLSX, CSV, TSV e TXT delimitado com o limite total do plano e chave de idempotência por sessão.
- O backend valida texto e estrutura XLSX, limita a leitura do multipart e rejeita planilhas com fórmulas, conteúdo ativo ou expansão excessiva.
- A migração `0005_uploads` grava arquivos e metadados em uma transação sob RLS. A API permite consultar metadados e excluir o lote na sessão de origem.

## Fase 02 · Planos e franquias

- Franquia por tenant em janela móvel (7 dias no Básico, 30 no Plus), aplicada em `POST /analyses`. Esgotada, a API responde `429 QUOTA_EXCEEDED` com `details.nextRelease`.
- Reserva atômica na transação do job, serializada por advisory lock por tenant. Repetir a `Idempotency-Key` não consome outra unidade.
- Conclusão consome. Falha e cancelamento devolvem a unidade, por trigger no banco.
- Novos endpoints `GET /usage` e `GET /subscriptions/current`. Plano indisponível responde `403 PLAN_UNAVAILABLE`.
- Migração `0004_quota`. Regras comerciais ainda pendentes ficam registradas em `docs/product/DECISOES_PENDENTES.md`.

## Fase 01 · Identidade e segurança

- Login Google via OpenID Connect com PKCE (S256), `state` e `nonce`. O ID token é validado por assinatura RS256 (JWKS do emissor), emissor, audiência, expiração, `nonce` e `email_verified`.
- Identidade por `(issuer, subject)`. Aprovisionamento idempotente de usuário, tenant, workspace, papel `owner` e plano Básico em uma única transação, serializada por advisory lock.
- Sessões opacas no banco (somente o hash SHA-256 do token), com expiração absoluta e revogação no logout.
- CSRF por double submit (`di_csrf` + `X-CSRF-Token`) em toda requisição que altera estado.
- Auditoria em `audit_events` para login, falha de login e logout.
- `di_api` não acessa `auth_sessions` nem `audit_events` diretamente: usa funções `SECURITY DEFINER` com `search_path` fixo.
- `/dev/session` e o provedor simulado ficam indisponíveis com `APP_ENV=production`, que também exige segredo, credenciais OIDC e cookies seguros.
- Migração `0003_sessions_audit`. Contrato novo: `POST /auth/google`, `GET /auth/callback`, `GET /auth/session`.

## 0.1.0 · Fase 0

- Fundação FastAPI, OpenAPI, SQLAlchemy, Alembic, PostgreSQL, Redis, Celery e Caddy.
- RLS com roles distintas para API e worker e dois tenants sintéticos.
- Adaptadores locais de identidade, armazenamento, pagamentos e IA.
- Procedimento determinístico para duas planilhas XLSX e um CSV regional, com processamento assíncrono e evidência de origem.
- Catálogo Básico e Plus com configuração versionada e preços comerciais pendentes.
- Suítes unitária e de integração, verificações Ruff e Mypy e workflow de CI.
