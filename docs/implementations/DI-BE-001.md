# DI-BE-001 · Identidade e segurança (Fase 01)

**Data** 06/12/2026
**Objetivo** Substituir a identidade simulada por login Google (OIDC) com sessões revogáveis, mantendo o modo demonstrativo apenas fora de produção.

## Entrega

- `app/integrations/oidc.py`: provedor Google, PKCE e validação do ID token.
- `app/modules/auth/service.py`: início e fim do login, sessões, CSRF, revogação e auditoria.
- `migrations/versions/0003_sessions_audit.py`: `tenant_plans`, `auth_sessions`, `audit_events` e funções `SECURITY DEFINER`.
- `app/integrations/mock.py`: `SimulatedOidcProvider` (RS256 real, chave efêmera) usado nos testes.
- `tests/test_auth.py`: 17 testes, 8 sem banco e 9 com PostgreSQL.

## Fluxo

1. `POST /api/v1/auth/google` gera `state`, `nonce` e PKCE, grava o cookie assinado `di_oauth` e devolve a URL do Google.
2. O Google redireciona para `GET /api/v1/auth/callback`. O backend confere o `state`, troca o código, valida o token, aprovisiona a conta e cria a sessão.
3. A resposta é um 303 para o frontend com os cookies `di_session` (HttpOnly) e `di_csrf` (legível). Em falha, o 303 vai para `/login?error=<código>`.
4. Requisições que alteram estado enviam `X-CSRF-Token`. `POST /auth/logout` revoga a sessão.

## Decisões

- **Sessão opaca em vez de JWT:** permite revogação imediata. O banco guarda apenas o hash.
- **Funções `SECURITY DEFINER`:** o aprovisionamento e a resolução de sessão ocorrem antes de existir contexto de tenant. Elas evitam conceder `INSERT` amplo a `di_api`.
- **Estado do login em cookie assinado:** dispensa tabela e Redis. Depende de `DEV_SESSION_SECRET` estável entre réplicas.
- **Nome do cookie:** `di_demo_session` passou a `di_session`. O modo demonstrativo agora cria uma sessão real no banco.

## Verificação

```sh
# PostgreSQL com as roles de infrastructure/postgres/01-roles.sh e migrações aplicadas
cd backend
DI_DB_TESTS=1 DI_TEST_ADMIN_URL=<url di_migrator> DATABASE_URL=<url di_api> uv run --locked pytest
uv run --locked ruff check . && uv run --locked mypy
```

Resultado: 28 passaram e 7 foram pulados (suíte do Compose). Ruff e Mypy sem erros. Migração testada em upgrade, downgrade e upgrade.

## Limitações

- Não foi validado contra o Google real: faltam credenciais e origens autorizadas. O `GoogleOidcProvider` foi exercitado apenas por meio da validação compartilhada com o provedor simulado, sem teste de rede para discovery e token endpoint.
- O Compose integral não foi reexecutado nesta entrega.
- O frontend ainda não envia `X-CSRF-Token` nem usa `/auth/google` em modo HTTP (Fase 18).
- Sem limitação de taxa, renovação deslizante nem revogação em massa.
