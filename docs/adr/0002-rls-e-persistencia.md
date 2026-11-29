# ADR 0002 · RLS transacional e estado durável

**Estado** Aceito na Fase 0.

Isolar recursos por RLS e chaves estrangeiras compostas. Fixar o contexto dentro de cada transação, para que a reutilização da conexão preserve as restrições. Manter estados e resultados de execução em PostgreSQL e usar Redis como fila. A operação depende de uma role de migração distinta e de testes executados com as roles que atendem os serviços.
