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

A identidade simulada representa um usuário que escolhe uma conta de teste na máquina local. A revogação por requisição, autenticação Google, LGPD operacional, limpeza programada e isolamento para ingestão de dados de cliente pertencem a fases posteriores. Aplique o ambiente somente a dados sintéticos.
