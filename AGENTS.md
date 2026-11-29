# Instruções para o repositório

- A fase vigente e seu estado estão em ROADMAP.md. Avance fases mediante aprovação do fundador.
- Trabalhe no backend modular e mantenha os contratos REST sob /api/v1. O frontend usa um projeto independente.
- Preserve as regras comerciais em configuração versionada. Registre as decisões pendentes antes de conectá-las à execução comercial.
- Execute consultas operacionais em contexto de tenant transacional. Use a role de migração exclusivamente para tarefas de schema e seed controlado.
- Use fixtures sintéticas, o lock de dependências e a suíte de integração para validar mudanças. Registre comandos e resultados observados.
- Mantenha credenciais e arquivos de cliente fora do repositório, dos logs e da telemetria.
