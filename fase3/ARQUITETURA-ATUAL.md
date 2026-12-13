# Arquitetura implementada e alvo de nuvem

O sistema conserva um servico de negocio Hexagonal/Clean Architecture e uma Auth independente. Os quatro projetos estao publicados em repositorios publicos independentes na conta isac-C-S, com main protegida por PR/CI. A branch isac do original preserva a referencia integrada; ver REPOSITORIOS-FASE3.md.

## Implementacao local comprovada

O cluster kind `oficina-local-fase3` tem dois nodes. Traefik encaminha CPF/JWKS para Auth HTTP e rotas de negocio para API. A Auth consulta somente `auth_clientes_v1` com usuario leitor, emite RS256 e publica chaves publicas. A API valida JWT, status atual e propriedade dos recursos. Login administrativo HS256 permanece separado. Auth HTTP em Pod nao equivale a Lambda implantada.

PostgreSQL 16 usa volume proprio. A API possui as migrations V001 a V004, executadas antes do rollout. Itens da OS preservam snapshots; IDs de catalogo nao possuem FK e o catalogo de origem pode ser removido. Historico de status usa intervalos UTC, no maximo um aberto por OS e transacao conjunta com a OS. Intervalos legados desconhecidos nao entram na media. Exclusao logica existente e cancelamento sao conceitos distintos; esta revisao documental nao altera nenhum deles.

API tem probes e HPA entre duas e cinco replicas. Carga local comprovou 2 -> 3 -> 2 replicas, sem exercitar o limite de cinco nem demonstrar capacidade cloud.

A observabilidade Kubernetes esta implantada: Prometheus/Grafana, Collector, Loki/Tempo, metricas API/Auth/gateway/PostgreSQL e recursos dos dois kubelets com TLS/RBAC restrito. Tres dashboards possuem 18, oito e 12 paineis. Logs API/Auth sao coletados; logs gateway ficam no stdout. O span DB CLIENT pertence a Auth, sem span SERVER PostgreSQL nativo. Alertmanager entrega as cinco regras ao webhook interno; dez transicoes firing/resolved foram confirmadas por canario isolado com regras originais, sem falhas na aplicacao ou mensagens externas.

## Responsabilidades e contratos

| Projeto | Dono e interface |
| --- | --- |
| `oficina-api` | Dominio, autorizacao, migrations, manifests/HPA da API e contrato das metricas de negocio; publica imagem e pacote de migrations por SHA. |
| `oficina-auth` | Validacao CPF, leitor SQL, emissao RS256/JWKS, adaptadores HTTP e Lambda; publica JAR/imagem. Chaves privadas sao entradas de runtime. |
| `oficina-infra-kubernetes` | Rede, cluster, addons, gateway e provisionamento dos coletores/dashboards/regras/entrega de alertas; fornece outputs explicitos de rede. |
| `oficina-infra-database` | Banco, volume/backups, usuarios tecnicos e permissoes restritas; fornece contrato de conexao e referencias privadas. Schema de negocio pertence a API. |

Ordem local: plataforma -> banco -> migrations API -> permissoes SQL -> Auth -> API -> gateway -> instrumentacao/alertas. Os wrappers preservam ownership e estados existentes; configuracoes privadas e segredos nao acompanham os fontes. Nao copiar state nem destruir recursos para reorganizar projetos.

## Arquitetura alvo e pendencias

AWS alvo: API Gateway HTTP integra Lambda para token/JWKS e VPC Link/ALB interno para API no EKS. A API busca JWKS pelo endpoint HTTP configurado do gateway, sem invocacao direta da Lambda. RDS e Lambda usam a rede fornecida pela plataforma. Homologacao e producao precisam de recursos, chaves, configuracao e estados separados.

Fontes Terraform de plataforma/addons/RDS existem, mas nao comprovam provisionamento. Raizes Terraform da Auth Lambda e entrada HTTP/VPC Link/ALB interno foram implementadas com validacao offline e AWS simulada. A Auth busca segredo em runtime, sem valor no Terraform. Overlay da API e workflow OIDC/ECR/migrations/EKS preparados e validados offline; ainda falta provisionar/aplicar IAM e bootstrap reais, executar a entrega, executar os pipelines preparados dos demais componentes e validar observabilidade/smoke remoto. Nao ha recursos AWS provisionados por esta etapa.

O [CI do commit 6c4e956](https://github.com/tatytur89/oficina_ddd/actions/runs/49052297855) passou nos quatro componentes. CD local e opt-in: owner precisa registrar runner confiavel, configurar entradas privadas e habilitar `LOCAL_CD_ENABLED`. CI aprovado com CD ignorado nao comprova entrega automatica. Protecoes, quatro repositorios, acesso da avaliacao e material final continuam externos a esta revisao.

## Diagramas e evidencias

- [Componentes, sequencia e ER atuais](oficina-api/docs/diagramas/README.md).
- [Observabilidade Kubernetes](oficina-api/docs/diagramas/observabilidade-kubernetes.svg).
- [Procedimento e limites dos alertas](oficina-infra-kubernetes/local/observability/kubernetes/ALERTS.md).
- [Matriz de requisitos e entrega](REQUISITOS-E-ENTREGA.md).

RFC/ADR registram motivacao e decisoes; trechos de contexto original nao descrevem falhas atuais. O ER foi confrontado com V001 a V004 e mapeamentos JPA; nenhuma migration ou funcionalidade foi alterada nesta revisao. Nao houve nova leitura do edital PDF.

O [CD AWS da API](ATIVAR-CD-AWS.md) depende da flag AWS_CD_ENABLED, environments protegidos e runner com acesso ao EKS. O job valida o pacote do mesmo run/SHA antes de obter credenciais, migra antes do rollout e confirma o commit pelo gateway. Terraform nao e aplicado por essa role.

Os [pipelines Terraform](CD-TERRAFORM-AWS.md) agora estao preparados nos projetos de infraestrutura e Auth, com plano salvo e estado protegido por root/ambiente. Os quatro projetos possuem caminhos de CD cloud independentes; nenhuma execucao AWS foi comprovada nesta preparacao.
