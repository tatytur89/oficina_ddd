# Oficina API

[Diagramas atualizados: dados, autenticacao e abertura, Kubernetes local e alvo AWS](docs/diagramas/README.md).

[CI/CD para Kubernetes local](docs/cd-local.md).

[Observabilidade local: metricas, logs, traces e verificacao](docs/observabilidade-local.md).

[Kubernetes local integrado: migracoes, API, Auth, gateway e HPA](k8s/fase3/README.md).

Aplicacao principal Java 21 / Spring Boot com arquitetura Hexagonal. Preserva os fluxos de OS e o login administrativo, e integra JWT de cliente emitido pela Function de autenticacao por CPF na etapa 5 local. [Arquitetura integrada](docs/fase3/README.md).

## Responsabilidades

Codigo de negocio, imagem Docker, manifests e migracoes do schema pertencem a este projeto. Cluster/rede e banco gerenciado pertencem aos projetos de infraestrutura separados. A Function pertence a oficina-auth; o gateway local e configurado em oficina-infra-kubernetes. Integracao local nao comprova deploy em nuvem.

```mermaid
flowchart LR
    C[Gateway local - 18091] --> W[REST / JWT administrativo ou de cliente]
    W --> J[Validacao RS256 / JWKS configurado]
    J --> F[Function Auth / chaves publicas]
    W --> A[Casos de uso e domínio]
    A --> P[Adaptadores JPA]
    P --> DB[(PostgreSQL externo)]
    A --> M[SMTP opcional / desabilitado no laboratório novo]
```

## Execução local independente

Requisitos: Java 21 para Maven, Python 3.11+, Git e Docker Compose v2. O Compose usa banco e volume do projeto `oficina-fase3-local`, sem acessar o cluster ou o banco legado e sem exigir Vault. Reexecuções retomam esse mesmo laboratório. Para outro workspace simultâneo, use um nome de projeto explícito diferente com `docker compose -p <nome>` em todos os comandos e outra `API_PORT`; não reutilize o nome de um laboratório com dados que deseja preservar.

```powershell
python scripts/create_local_env.py
./mvnw.cmd -B verify -Ddependency-check.skip=true
python scripts/package_migrations.py
docker compose up --build -d
```

Swagger: `http://localhost:18089/swagger-ui/index.html`. Health: `http://localhost:18089/actuator/health`. Login: `POST /api/v1/auth/login` com `ADMIN_USER`/`ADMIN_PASSWORD` do `.env` gerado localmente. As credenciais não são impressas nem versionadas. O SMTP permanece desabilitado. [Coleção Postman](postman/Oficina-DDD.postman_collection.json): ajustar a URL para a porta 18089 e usar as credenciais locais.

O migrador executa antes da API, usando `migrate.sh` e SQL do pacote `target/migrations/`; a API usa validação de schema, não criação automática. Após adicionar uma migração SQL, regenerar o pacote e recriar o serviço de migração antes de subir a nova API. O manifesto registra hashes para conferência da integridade do pacote, sem torná-lo imutável. O runner protege versões já instaladas pelo histórico SHA no banco, rejeita alterações nessas versões e aceita reexecução de migrações idênticas.

Compose e CI usam `Dockerfile.runtime`, que copia apenas o JAR produzido pelo `verify`; Java 21/Maven são usados no host/runner uma vez. Seu arquivo de ignore específico permite somente `target/*.jar`, sem `.env` ou outros artefatos. O Dockerfile original com compilação interna permanece disponível para builds independentes; não é necessário usá-lo para repetir a compilação de um JAR já validado.

Para aplicar novas versões em um laboratório já iniciado, execute explicitamente o migrador; `up` sozinho pode reutilizar o contêiner que já terminou:

```powershell
python scripts/package_migrations.py
./mvnw.cmd -B verify -Ddependency-check.skip=true
docker compose run --rm migrations
docker compose up --build -d api
```

```powershell
docker compose logs --tail 50 migrations
docker compose down
```

`down` preserva o volume. Não usar `down -v` em ambiente com dados que deseja manter. A porta externa padrão é 18089; `API_PORT` permite alterá-la.

## Verificações e CI

```powershell
./mvnw.cmd -B verify -Ddependency-check.skip=true
python scripts/package_migrations.py
```

O CI verifica a aplicação, constrói imagem Docker sem SMTP e publica o pacote de migrações e relatórios. Não faz deploy em nuvem nesta etapa. A checagem OWASP pode ser habilitada com chave NVD em etapa posterior. Testes PostgreSQL opt-in continuam disponíveis conforme `OFICINA_TEST_DATABASE_*` e exigem banco descartável; nunca apontar esses testes a produção.

## Regressao em PostgreSQL - etapa 6

O job independente `postgres-flows` executa os fluxos criticos em PostgreSQL real, alem do job `verify` existente. A execucao local usa Java 21, Python 3.12 e Docker Linux disponivel:

```powershell
python scripts/check_postgres_flows.py
```

O runner prepara um PostgreSQL 16 descartavel com container/credencial/porta proprios e um banco separado para cada uma das seis classes selecionadas, incluindo o historico de status e a media por OS/status em janela UTC, evitando colisao entre fixtures. Aplica as migracoes versionadas pelo migrador da API em cada banco e executa os testes com `ddl-auto=validate`. Nao reutiliza a instancia, os volumes ou as credenciais do Compose principal. Os containers criados pelo teste sao removidos ao terminar, inclusive quando os testes falham.

As verificacoes incluem abertura/valores e historico da OS, aprovacao/recusa e replay, rollback de estoque, concorrencia entre ordens, status administrativo do cliente e autorizacao de acesso aos recursos do proprio cliente. O CI preserva copias sanitizadas dos relatorios Surefire e logs em `target/postgres-flows/`, junto do resumo `target/postgres-flows-summary.json`; nao publica relatorios brutos neste job. Esses dados sao de fixtures descartaveis; nao executar a regressao usando dados reais.

Validacao mais recente: seis classes e 43 testes PostgreSQL aprovados, incluindo os dois cenarios de media por OS/status. A API snapshot implantada ficou 2/2 Ready; o endpoint Prometheus expos os tres gauges novos, janela de 30 dias e consulta_sucesso=1. Em verificacao posterior e separada no Compose, o Grafana confirmou provisionamento de 18 paineis e as 15 consultas Prometheus retornaram sucesso, com as novas series coletadas e log/trace correlacionados. Essa verificacao Compose nao substitui a coleta Kubernetes, posteriormente aplicada e validada com dashboards, logs/traces e entrega local de alertas; ver [arquitetura atual](../ARQUITETURA-ATUAL.md).

O harness deriva sua propria conexao; ele e preferivel a fornecer `OFICINA_TEST_DATABASE_*` manualmente. Alguns testes antigos permitem configurar `ddl-auto=create-drop` quando essas variaveis sao usadas sem o contrato completo: nunca aponta-los ao banco persistente, homologacao ou producao. O runner da etapa 6 usa validacao do schema migrado, sem delegar DDL ao Hibernate.

Essa regressao comprova o comportamento local no PostgreSQL. Ela nao provisiona nuvem, nao envia SMTP e nao substitui os testes de gateway/Lambda/IAM/RDS reais de homologacao.

## Autenticacao integrada - etapa 5 local

A API valida JWT RS256 da Function e autoriza o cliente apenas nos recursos permitidos e proprios. O administrador continua usando o JWT HS256 existente. [Configuracao, permissoes e verificacoes](docs/autenticacao-clientes.md).

No Compose, `CLIENT_AUTH_ENABLED` usa `true` por padrao e `CLIENT_AUTH_JWKS_URI` usa `http://auth:8080/.well-known/jwks.json`; o emissor e `urn:oficina:auth:local`. A Function precisa estar acessivel pelo alias `auth` na rede do laboratorio. Para executar somente os fluxos administrativos, pode-se definir `CLIENT_AUTH_ENABLED=false` no ambiente e recriar a API. Fora desse Compose o recurso e opt-in, desabilitado por padrao.

A entrada integrada e `http://127.0.0.1:18091`, fornecida pelo gateway do projeto Infra Kubernetes. API direta permanece em 18089 e Function direta em 18090, ambas loopback. O gateway nao publica `/actuator`; a API mantem seus healthchecks locais para o laboratorio. Nenhum deploy cloud e anunciado nesta etapa.

## Status do cliente - etapa 3

Cadastro e consultas retornam `status` (`ATIVO` ou `INATIVO`). Clientes novos e existentes antes da V003 iniciam ATIVO. Editar os dados cadastrais preserva o estado atual.

```http
PATCH /api/v1/clientes/1/status
Authorization: Bearer <token-do-administrador>
Content-Type: application/json

{"status":"INATIVO"}
```

Use ATIVO para reativar. Somente ADMIN pode alterar o status. Respostas: 200 atualizado, 400 ID/status/JSON invalido, 403 sem permissao e 404 cliente inexistente. Repetir a mesma mudanca preserva os outros dados e o historico de OS.

[Modelo, interface SQL e rollout](docs/modelo-clientes.md). A view `public.auth_clientes_v1` fornece somente cliente_id, CPF e status; inclui inativos e exclui CNPJ. A Function autentica por CPF e a API valida seu JWT quando habilitado. O login administrativo permanece separado. A [matriz de permissoes e configuracao local](docs/autenticacao-clientes.md) descreve os acessos do cliente.

## Contrato de migração e Kubernetes

O pacote `target/oficina-migrations.tar.gz` contém `V*.sql`, `migrate.sh` e `manifest.json` com origem e hashes. O Terraform do banco não lê arquivos deste projeto. O rollout Kubernetes futuro deve executar este pacote em Job antes da aplicação, com endpoint e referência de Secret fornecidos explicitamente pelo ambiente.

`k8s/base` e `k8s/local` conservam os manifests anteriores. O laboratorio integrado novo usa `k8s/fase3`, sem depender de caminhos de outros repositorios: recebe outputs, credenciais e pacote de migracoes explicitamente. O gateway Compose da etapa 5 continua disponivel; o CD de nuvem permanece pendente.

Não copiar kubeconfig, senhas ou estados Terraform para este repositório. A publicação e o CD de homologação/produção são etapas posteriores.

## Release e CD local

O [guia de CI/CD local](docs/cd-local.md) descreve artefatos, gates, runner privado e configuracao. As branches dev e main usam o mesmo ambiente LOCAL; homologacao e producao na nuvem permanecem pendentes.


## Contrato de entrada cloud

`scripts/render_cloud_binding.py` gera offline TargetGroupBinding IP para Service oficina-api:8080 em oficina-dev/oficina-prod. Recebe outputs JSON explicitos da raiz cloud/entry da infraestrutura; valida ambiente, namespace e formatos, sem AWS/kubectl/apply. [Ordem de implantacao e limites](../oficina-infra-kubernetes/cloud/entry/README.md). O renderizador cloud e o workflow OIDC da API estao preparados; configuracao/bootstrap e execucao reais permanecem pendentes. Ver [guia AWS](../ATIVAR-CD-AWS.md).

Entrega cloud: `scripts/deploy_cloud_release.py` exige modo --validate-only (offline) ou --apply explicito. Valida release/config/cluster/ownership, publica imagem por digest, espera migrations e rollout e confere commit pelo gateway. Nao provisiona infraestrutura nem Secrets. [Manifests e contrato](k8s/cloud/README.md).
