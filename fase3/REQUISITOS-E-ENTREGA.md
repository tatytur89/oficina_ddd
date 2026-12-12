# Fase 3: requisitos, evidencias e entrega

Base: levantamento anterior do edital da Fase 3, confrontado com os fontes e com as validacoes registradas durante a implementacao. O PDF nao foi reaberto nesta revisao; esta matriz nao reproduz trechos literais nem substitui a conferencia final do documento pela equipe.

**Completo LOCAL** significa implementado e validado no laboratorio, sem equivaler a atendimento de uma exigencia de nuvem. **Parcial** significa que existe implementacao ou evidencia relevante, mas falta uma parte da entrega. **Pendente** significa que nao ha comprovacao de conclusao. Nao se atribui nota ou percentual a evidencias de naturezas diferentes.

## Matriz

| Requisito levantado | Estado | Evidencia existente | Proxima acao |
| --- | --- | --- | --- |
| Separar aplicacao, autenticacao, infraestrutura Kubernetes e banco | Parcial | Quatro projetos independentes sob `fase3/`, publicados juntos no repositorio original por escolha de trabalho da equipe. | Publicar os quatro repositorios remotos exigidos; diretorios nao substituem repositorios. |
| Controle de branches, revisao e acesso da avaliacao | Pendente | Fontes publicados em `isac`; workflows preparados. Permissao atual permite push, sem administracao. | Owner configurar protecoes e acessos, confirmar permissao da conta avaliadora e registrar os links finais. |
| Autenticacao de cliente por CPF com funcao serverless | Parcial | [Auth Java](oficina-auth/README.md): CPF validado, consulta ao leitor PostgreSQL, cliente ativo, JWT RS256/JWKS; adaptador HTTP local e adaptador de evento Lambda. Fluxo executado localmente. | Provisionar a funcao na nuvem, IAM, configuracao/chaves e conectividade; validar invocacao real. O adaptador Lambda nao comprova uma Lambda implantada. |
| Status do cliente e consulta restrita para autenticacao | Completo LOCAL | Migracao V003, status ATIVO/INATIVO, view `auth_clientes_v1`, usuario leitor de privilegio minimo; testes PostgreSQL de status e autorizacao. | Reproduzir permissoes e conectividade no banco do ambiente remoto. Status de cliente nao e status de OS. |
| Identidade, autorizacao e isolamento dos dados de cada cliente | Completo LOCAL | API valida assinatura/claims RS256, chaves JWKS e status atual; ownership de OS/veiculo e restricao administrativa. Testes e verificacoes HTTP locais. | Repetir os cenarios pelo gateway real do ambiente remoto. |
| Gateway integrando autenticacao e aplicacao | Parcial | Traefik local com rotas Auth/JWKS/API e limite agregado de 10 requisicoes/s, burst 20 no login; rotas/probes verificadas no laboratorio. | Implementar gateway cloud e sua integracao privada. API Gateway/VPC Link da arquitetura proposta ainda nao foram implementados. |
| Kubernetes e infraestrutura como codigo | Parcial | Cluster kind isolado com dois nodes; Terraform local aplicado. Fontes estaticos de EKS/rede/addons presentes em [infra Kubernetes](oficina-infra-kubernetes/README.md). | Provisionar e validar infraestrutura em nuvem com outputs e estados privados por ambiente. IaC validada estaticamente nao comprova provisionamento AWS. |
| Banco independente e infraestrutura como codigo | Parcial | PostgreSQL 16.16 local, PVC novo, migracoes da API e testes reais em PostgreSQL; fontes Terraform de RDS presentes em [infra Banco](oficina-infra-database/README.md). | Aplicar e validar banco remoto, seguranca, backups e integracao com API/funcao. RDS nao foi provisionado nesta etapa. |
| Deploy, probes e escalabilidade da aplicacao | Completo LOCAL | API/Auth/banco implantados no cluster isolado; readiness/liveness, metricas e HPA configurado entre 2 e 5 replicas. | Validar escalabilidade sob carga e no cluster remoto. Configuracao e disponibilidade de metricas nao comprovam teste de estresse nem escalonamento sob carga. |
| CI dos quatro componentes | Parcial | CI real aprovado no commit `80ef951`, [execucao 48892207525](https://github.com/tatytur89/oficina_ddd/actions/runs/48892207525), com quatro componentes no workflow raiz. Workflows independentes preservados dentro dos projetos. | Reproduzir CI nos quatro repositorios remotos quando publicados e manter checks obrigatorios. |
| CD automatico | Parcial | Workflow raiz opt-in, artefatos por SHA, validacao de integridade, ordem plataforma/banco/migracoes/Auth/API. Pacotes e rollout local foram validados; planos finais de cinco recursos Terraform ficaram sem alteracoes. | Owner cadastrar runner confiavel e configurar entradas/flag. O job `deploy-local` ficou **SKIPPED**, portanto nao comprova uma entrega automatica executada pelo GitHub. Ver [ativacao](ATIVAR-CD-LOCAL.md). |
| Homologacao e producao | Pendente | Contratos e proposta documental; laboratorio local unico. | Implantar e validar ambientes realmente separados, com configuracao, estados, acesso e promocao de versao. Branches ou um unico cluster local nao comprovam dois ambientes. |
| Metricas de latencia, CPU, memoria, disponibilidade e uptime | Completo LOCAL | Prometheus/Grafana locais, metricas HTTP/JVM/processo e disponibilidade; painel provisionado. | Cobrir nodes/pods e componentes remotos no ambiente final. CPU/memoria do processo local nao representam toda a infraestrutura Kubernetes. |
| Dashboards de OS diarias, tempos por status e erros de integracao | Completo LOCAL | [Observabilidade](oficina-api/docs/observabilidade-local.md): 18 paineis provisionados no Grafana Compose e 15 consultas Prometheus executadas com sucesso; volume diario SQL, historico V004 e media por OS/status com amostras/janela UTC implementados, alem de SMTP/JWKS e erros de processamento. API snapshot 2/2 Ready expoe os tres novos gauges no endpoint Prometheus, janela 30 e consulta_sucesso=1. | Reproduzir e validar coleta em Kubernetes e nos ambientes remotos. O laboratorio observado nesta verificacao e Compose; ver contrato abaixo. |
| Logs estruturados, correlacao e traces | Completo LOCAL | ECS/JSON, identificador de correlacao, trace ID, OTel Collector, Loki e Tempo. Requisicao local com log e trace correlacionados foi comprovada. | Repetir coleta/correlacao entre gateway, funcao e API no ambiente final; manter protecao de dados sensiveis. |
| Alertas de falhas/processamento de OS e indisponibilidade | Completo LOCAL | Cinco regras: indisponibilidade, erro de processamento OS, erro de integracao, OS demorada e falha de consulta das metricas de negocio. Alertas de OS demorada e indisponibilidade foram observados em firing e resolved. | Validar as demais condicoes e o canal de notificacao definido para o ambiente final. Regras locais nao comprovam notificacao externa. |
| Testes de fluxos criticos e integridade das entregas | Completo LOCAL | API atual: 542 testes, 539 aprovados e 3 opt-in ignorados, cobertura aprovada; regressao PostgreSQL atual com 43 testes aprovados em seis classes; Auth Maven verify e validadores de pacote/imagem; verificacoes HTTP no cluster. | Reexecutar os gates no commit final e os testes de integracao apos provisionar os ambientes remotos. Contagens sao evidencias registradas, nao promessa de cobertura de todos os cenarios. |
| Documentacao de arquitetura, decisoes, contratos e diagramas | Parcial | RFC, ADR, OpenAPI, componentes/sequencia, READMEs e instrucoes operacionais presentes. [Diagrama ER](oficina-api/docs/diagramas/modelo-dados.mmd) adicionado nesta revisao. | Conferir consistencia com implementacao, revisar ER e inserir links definitivos dos repositorios/ambientes. |
| Material final, links e acesso para avaliacao | Pendente | Fontes e instrucoes disponiveis no repositorio original. | Preparar o PDF final, conferir links e confirmar acesso da conta avaliadora. O video e responsabilidade da colega; nao integra o trabalho de implementacao deste levantamento. |

## Contrato implementado de tempo por OS/status

A consulta agora soma duracoes de intervalos fechados conhecidos por OS/status e depois calcula a media entre OS distintas. Reentradas no mesmo status somam tempo na mesma OS sem aumentar seu peso na media. O recorte movel UTC seleciona fim >= agora menos N dias e fim < agora, excluindo intervalos abertos, futuros e de inicio desconhecido. `OBSERVABILITY_STATUS_WINDOW_DAYS` define N, padrao 30 e limites de 1 a 365.

O gauge `oficina_os_tempo_status_os_seconds` fornece a media, `oficina_os_tempo_status_os_amostras` o denominador e `oficina_os_tempo_status_janela_dias` o recorte configurado. Zero sem amostras significa ausencia de dados elegiveis, nao processamento instantaneo. A idade ativa permanece separada. Os agregados globais usam max entre replicas, nunca soma. O FunctionTimer antigo continua exposto para compatibilidade, sem alimentar a nova media do dashboard.

A suite completa e a validacao estatica do dashboard passaram. A regressao PostgreSQL passou com 43 testes em seis classes, incluindo dois testes do novo calculo. A API snapshot implantada ficou 2/2 Ready e seu endpoint Prometheus expos as tres series novas como gauges, janela 30 e consulta_sucesso=1. A verificacao posterior do Compose confirmou Grafana real com 18 paineis, 15 consultas Prometheus bem-sucedidas, amostras por status e janela 30. Tempo e Loki confirmaram trace/correlacao da mesma requisicao. Isso fecha a pendencia local dos paineis; nao comprova coleta no Kubernetes ou na nuvem. A formula segue a proposta documental do projeto; sem reabrir o PDF, nao se atribui a ele uma formula literal.

## Ordem pratica das pendencias

**Acoes externas / owner:**

1. Disponibilizar os quatro repositorios remotos e configurar protecoes/acesso da avaliacao.
2. Para demonstrar CD local, preparar o runner e os quatro JSON privados, conferir planos/pacotes e habilitar a flag pelo owner. CI verde com CD ignorado ainda nao fecha esse item.
3. Disponibilizar acesso e recursos de nuvem; provisionar/validar homologacao e producao, incluindo banco, Kubernetes, funcao e gateway privado.
4. Consolidar PDF e links finais com os responsaveis pela entrega; video permanece com a colega.

**Implementacao e verificacao que podem avancar localmente:**

1. Reproduzir a coleta e os paineis no Kubernetes e no ambiente remoto; a verificacao Compose dos 18 paineis e novas series ja passou.
2. Revisar ER e reconciliar RFC/ADR/READMEs com o estado atual, distinguindo proposta, execucao local e nuvem.
3. Completar IaC da funcao/autenticacao e gateway cloud/VPC Link e seus contratos de IAM/rede; validar estaticamente sem alegar deploy.
4. Preparar carga controlada para verificar HPA, cenarios de alertas restantes e os smokes dos futuros ambientes. A comprovacao dos servicos AWS depende de execucao real posterior.

Nao ha nota ou percentual nesta matriz: ter uma simulacao local funcional nao permite marcar provisionamento cloud, quatro repositorios remotos ou CD ignorado como concluidos.
