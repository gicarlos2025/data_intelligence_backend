# Limites e controles de segurança

| Ativo ou fronteira | Controle da Fase 0 |
| --- | --- |
| Tenant e sessão | Identidade determinada no servidor. Cookies assinados e contexto RLS transacional. |
| Banco | API e worker sem privilégio de dono, superusuário ou bypass RLS. Migração usa role isolada. |
| Rede | Caddy escuta em loopback no host. PostgreSQL, Redis, API e worker ficam na rede interna. |
| Dados analíticos | Somente as chaves fixas das amostras podem iniciar análise. XLSX sintéticos são lidos com openpyxl em modo leitura e células com fórmulas são rejeitadas. |
| Armazenamento | Prefixo por UUID do tenant, validação de caminho e escrita atômica. |
| Observabilidade | Eventos sem corpo, cookies ou credenciais. Valores de input rejeitados são omitidos dos erros. |
| Fila | Mensagens JSON em rede privada, com IDs. O worker valida a visibilidade da execução sob RLS. |

## Controles adicionais da Fase 01

| Ameaça | Controle |
| --- | --- |
| Token forjado ou de outro cliente | Assinatura RS256 pelo JWKS do emissor, com `kid` único. Emissor, audiência, expiração, `nonce` e `email_verified` obrigatórios. `alg` restrito a RS256, o que bloqueia `none` e HS256. |
| Interceptação do código de autorização | PKCE S256. O verifier fica só no cookie assinado `di_oauth`. |
| Login CSRF e replay do callback | `state` comparado em tempo constante, cookie com validade de 10 minutos, `HttpOnly`, `SameSite=Lax`, restrito a `/api/v1/auth` e apagado após o uso. |
| Roubo de cookie de sessão | Token opaco, hash no banco, `HttpOnly`, `SameSite=Strict`, `Secure` em produção, expiração absoluta e revogação imediata. |
| CSRF em escrita | Double submit com comparação do hash em tempo constante, somada à checagem de `Origin`. |
| Escalada pela role da API | Sem acesso direto a sessões e auditoria. Funções `SECURITY DEFINER` com `search_path` fixo e `EXECUTE` só para `di_api`. |
| Contas duplicadas em login concorrente | Advisory lock por `(issuer, subject)` dentro da transação de aprovisionamento. |

| Estouro de franquia por requisições concorrentes | Advisory lock por tenant na transação que cria o job e a reserva. Teste com 12 requisições paralelas libera exatamente 5. |
| Adulteração da franquia pela API | `di_api` só lê e insere reservas `reserved`. A transição de estado ocorre por trigger `SECURITY DEFINER`. |

Pendências: renovação deslizante da sessão, revogação em massa por usuário, política de retenção da auditoria e limitação de taxa nos endpoints de login.

A identidade simulada representa um usuário que escolhe uma conta de teste na máquina local. A revogação por requisição, autenticação Google, LGPD operacional, limpeza programada e isolamento para ingestão de dados de cliente pertencem a fases posteriores. Aplique o ambiente somente a dados sintéticos.
