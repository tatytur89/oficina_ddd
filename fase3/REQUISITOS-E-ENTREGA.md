# Fase 3: requisitos, evidencias e entrega

Base: levantamento anterior do edital da Fase 3, confrontado com os fontes e com as validacoes registradas durante a implementacao. O PDF nao foi reaberto nesta revisao; esta matriz nao reproduz trechos literais nem substitui a conferencia final do documento pela equipe.

**Completo LOCAL** significa implementado e validado no laboratorio, sem equivaler a atendimento de uma exigencia de nuvem. **Parcial** significa que existe implementacao ou evidencia relevante, mas falta uma parte da entrega. **Pendente** significa que nao ha comprovacao de conclusao. Nao se atribui nota ou percentual a evidencias de naturezas diferentes.

## Matriz

| Requisito levantado | Estado | Evidencia existente | Proxima acao |
| --- | --- | --- | --- |
| Separar aplicacao, autenticacao, infraestrutura Kubernetes e banco | Completo | [Quatro repositorios publicos independentes](REPOSITORIOS-FASE3.md) publicados em isac-C-S por PR apos CI aprovado. | Manter evolucao independente e links da entrega atualizados. |
| Controle de branches, revisao e acesso da avaliacao | Parcial | Main protegida nos quatro repos: PR/CI obrigatorios, regras para admins, sem force push/exclusao; branches dev criadas. Convites soat-architecture enviados. | Confirmar aceite dos quatro convites pela conta avaliadora; nao confundir convite pendente com acesso de colaborador aceito. |
| Autenticacao de cliente por CPF com funcao serverless | Parcial | [Auth Java](oficina-auth/README.md): CPF validado, consulta ao leitor PostgreSQL, cliente ativo, JWT RS256/JWKS; adaptador HTTP local e adaptador de evento Lambda. Fluxo executado localmente. | Terraform Function/IAM e bootstrap Secrets Manager implementados; provisionar com configuracao/chaves/conectividade reais e validar invocacao. O adaptador Lambda nao comprova uma Lambda implantada. |
| Status do cliente e consulta restrita para autenticacao | Completo LOCAL | Migracao V003, status ATIVO/INATIVO, view `auth_clientes_v1`, usuario leitor de privilegio minimo; testes PostgreSQL de status e autorizacao. | Reproduzir permissoes e conectividade no banco do ambiente remoto. Status de cliente nao e status de OS. |
| Identidade, autorizacao e isolamento dos dados de cada cliente | Completo LOCAL | API valida assinatura/claims RS256, chaves JWKS e status atual; ownership de OS/veiculo e restricao administrativa. Testes e verificacoes HTTP locais. | Repetir os cenarios pelo gateway real do ambiente remoto. |
| Gateway integrando autenticacao e aplicacao | Parcial | Traefik local com rotas Auth/JWKS/API e limite agregado de 10 requisicoes/s, burst 20 no login; rotas/probes verificadas no laboratorio. | Fontes cloud/entry implementam HTTP API, VPC Link e ALB interno HTTPS, com contratos testados por mock. Provisionar, vincular targets API e validar integracao real. |
| Kubernetes e infraestrutura como codigo | Parcial | Cluster kind isolado com dois nodes; Terraform local aplicado. Fontes estaticos de EKS/rede/addons presentes em [infra Kubernetes](oficina-infra-kubernetes/README.md). | Provisionar e validar infraestrutura em nuvem com outputs e estados privados por ambiente. IaC validada estaticamente nao comprova provisionamento AWS. |
| Banco independente e infraestrutura como codigo | Parcial | PostgreSQL 16.16 local, PVC novo, migracoes da API e testes reais em PostgreSQL; fontes Terraform de RDS presentes em [infra Banco](oficina-infra-database/README.md). | Aplicar e validar banco remoto, seguranca, backups e integracao com API/funcao. RDS nao foi provisionado nesta etapa. |
| Deploy, probes e escalabilidade da aplicacao | Completo LOCAL | API/Auth/banco implantados no cluster isolado; readiness/liveness, metricas e HPA 2..5; carga local validou 2 -> 3 -> 2 Pods Ready, pico CPU 82%, 55.553 HTTP 200/zero erros em 180s, 308,63 RPS efetivos (limite 400). | Validar capacidade e escalabilidade dos ambientes remotos. O teste local nao comprova carga cloud nem exercitou cinco replicas; ver [procedimento HPA](oficina-infra-kubernetes/local/observability/kubernetes/HPA.md). |
| CI dos quatro componentes | Completo | CI independente aprovado nas publicacoes dos [quatro repositorios](REPOSITORIOS-FASE3.md), com checks obrigatorios na main. | Manter checks e gates nos proximos PRs; CI aprovado nao comprova CD AWS executado. |
| CD automatico | Parcial | Workflow raiz opt-in, artefatos por SHA, validacao de integridade, ordem plataforma/banco/migracoes/Auth/API. Pacotes e rollout local foram validados; planos finais de cinco recursos Terraform ficaram sem alteracoes. | Owner cadastrar runner confiavel e configurar entradas/flag. O job `deploy-local` ficou **SKIPPED**, portanto nao comprova uma entrega automatica executada pelo GitHub. Ver [ativacao](ATIVAR-CD-LOCAL.md). |
| Homologacao e producao | Pendente | Contratos e proposta documental; laboratorio local unico. | Implantar e validar ambientes realmente separados, com configuracao, estados, acesso e promocao de versao. Branches ou um unico cluster local nao comprovam dois ambientes. |
| Metricas de latencia, CPU, memoria, disponibilidade e uptime | Completo LOCAL | Metricas HTTP/JVM/processo da API; extensao [recursos Kubernetes](oficina-infra-kubernetes/local/observability/kubernetes/RESOURCES.md) com dois kubelets UP/TLS verificado e CPU/memoria de 10 Pods Ready/13 containers conferidos. Dashboard de recursos com oito consultas reais aprovadas, separado dos 18 paineis da aplicacao. | Reproduzir a coleta nos ambientes remotos e ampliar indicadores funcionais dos demais componentes. CPU dos nodes em cores e memoria working set em bytes. |
| Dashboards de OS diarias, tempos por status e erros de integracao | Completo LOCAL | [Observabilidade](oficina-api/docs/observabilidade-local.md): 18 paineis provisionados no Grafana Compose e 15 consultas Prometheus executadas com sucesso; volume diario SQL, historico V004 e media por OS/status com amostras/janela UTC implementados, alem de SMTP/JWKS e erros de processamento. Modulo completo Kubernetes validado com 18 paineis, 15 consultas Prometheus, dois targets API UP, janela 30 e cinco regras saudaveis; gauges SQL disponiveis em ambas as replicas. | Reproduzir nos ambientes remotos; manter distincao entre baseline Kubernetes de 15 paineis e extensao completa de 18 paineis com logs/traces. Ver [modulo Kubernetes](oficina-infra-kubernetes/local/observability/kubernetes/README.md). |
| Logs estruturados, correlacao e traces | Completo LOCAL | ECS/JSON, identificador de correlacao, trace ID, OTel Collector, Loki e Tempo. Requisicoes no Compose e no Kubernetes com log JSON e trace correlacionados foram comprovadas. No Kubernetes, sidecars leem os arquivos JSON da API e da Auth e enviam ao Collector/Loki; traces seguem ao Tempo. Gateway tem JSON stdout correlacionado, nao coletado no Loki. A cadeia gateway -> Auth SERVER -> consulta CLIENT foi conferida por trace ID e parent IDs; nao ha span SERVER nativo PostgreSQL. | Instrumentacao e correlacao locais de Auth/banco/gateway concluidas; reproduzir no ambiente final e manter protecao de dados sensiveis. |
| Alertas de falhas/processamento de OS e indisponibilidade | Completo LOCAL | Cinco regras: indisponibilidade, erro de processamento OS, erro de integracao, OS demorada e falha de consulta das metricas de negocio. Alertas de OS demorada e indisponibilidade foram observados em firing e resolved. | Cinco ciclos firing/resolved e entrega webhook local validados com canario isolado e regras originais. Reproduzir no ambiente final e validar seu canal externo de notificacao. |
| Testes de fluxos criticos e integridade das entregas | Completo LOCAL | API atual: 546 testes, 543 aprovados e 3 opt-in ignorados, cobertura aprovada; regressao PostgreSQL atual com 43 testes aprovados em seis classes; Auth Maven verify e validadores de pacote/imagem; verificacoes HTTP no cluster. | Reexecutar os gates no commit final e os testes de integracao apos provisionar os ambientes remotos. Contagens sao evidencias registradas, nao promessa de cobertura de todos os cenarios. |
| Documentacao de arquitetura, decisoes, contratos e diagramas | Parcial | RFC, ADR, OpenAPI, componentes/sequencia, READMEs e instrucoes operacionais presentes. [Diagrama ER](oficina-api/docs/diagramas/modelo-dados.mmd) adicionado nesta revisao. | Revisao local concluida: ER, diagramas e RFC/ADR reconciliados com implementacao. Inserir links definitivos e revisar novamente apos implantacao cloud. |
| Material final, links e acesso para avaliacao | Pendente | Fontes e instrucoes disponiveis no repositorio original. | Preparar o PDF final, conferir links e confirmar acesso da conta avaliadora. O video e responsabilidade da colega; nao integra o trabalho de implementacao deste levantamento. |

## Contrato implementado de tempo por OS/status

A consulta agora soma duracoes de intervalos fechados conhecidos por OS/status e depois calcula a media entre OS distintas. Reentradas no mesmo status somam tempo na mesma OS sem aumentar seu peso na media. O recorte movel UTC seleciona fim >= agora menos N dias e fim < agora, excluindo intervalos abertos, futuros e de inicio desconhecido. `OBSERVABILITY_STATUS_WINDOW_DAYS` define N, padrao 30 e limites de 1 a 365.

O gauge `oficina_os_tempo_status_os_seconds` fornece a media, `oficina_os_tempo_status_os_amostras` o denominador e `oficina_os_tempo_status_janela_dias` o recorte configurado. Zero sem amostras significa ausencia de dados elegiveis, nao processamento instantaneo. A idade ativa permanece separada. Os agregados globais usam max entre replicas, nunca soma. O FunctionTimer antigo continua exposto para compatibilidade, sem alimentar a nova media do dashboard.

A API e a regressao PostgreSQL passaram nas validacoes registradas. Os 18 paineis da aplicacao e oito paineis adicionais de recursos Kubernetes foram provisionados e consultados; CPU/memoria dos dois nodes e dos Pods/containers da Fase 3 foram conferidas. Loki/Tempo confirmaram log e trace da mesma requisicao. A suite atual de observabilidade tem 89 testes aprovados. Essas evidencias sao locais; Auth/banco/gateway locais tambem foram validados na extensao de componentes, e os ambientes cloud continuam pendentes. A formula segue a proposta documental do projeto; sem reabrir o PDF, nao se atribui a ele uma formula literal.

## Ordem pratica das pendencias

**Acoes externas / owner:**

1. Confirmar aceite de soat-architecture nos quatro repositorios ja publicados/protegidos.
2. Para demonstrar CD local, preparar o runner e os quatro JSON privados, conferir planos/pacotes e habilitar a flag pelo owner. CI verde com CD ignorado ainda nao fecha esse item.
3. Disponibilizar acesso e recursos de nuvem; provisionar/validar homologacao e producao, incluindo banco, Kubernetes, funcao e gateway privado.
4. Consolidar PDF e links finais com os responsaveis pela entrega; video permanece com a colega.

**Implementacao e verificacao que podem avancar localmente:**

1. Reproduzir as cinco regras e a entrega de alertas nos ambientes remotos. Instrumentacao local de API/Auth/banco/gateway e recursos de nodes/pods ja foram validados.
2. Manter ER/RFC/ADR/READMEs reconciliados apos as proximas implementacoes. A revisao local atual foi concluida; ver [arquitetura atual](ARQUITETURA-ATUAL.md).
3. Aplicar/validar os contratos cloud e orquestrar os demais componentes; overlay e CD/OIDC da API estao preparados offline. IaC Function/gateway foi implementada e validada offline; provisionamento e smoke AWS permanecem pendentes.
4. Preparar os smokes/carga e canais externos de notificacao dos futuros ambientes. A carga HPA local e a verificacao de telemetria posterior ja passaram. A comprovacao dos servicos AWS depende de execucao real posterior.

Nao ha nota ou percentual nesta matriz: ter uma simulacao local funcional nao permite marcar provisionamento cloud, quatro repositorios remotos ou CD ignorado como concluidos.

## Evidencia da carga HPA local

O relatorio final com `status=passed` registrou limite de 400 RPS, 24 workers e 180 segundos; vazao efetiva 308,63 RPS, 55.553 GETs HTTP 200 e zero erros. O HPA permaneceu 2..5/CPU-alvo 70% e escalou 2 -> 3 -> 2 Pods Ready, com pico de CPU 82%; spec, imagem e template permaneceram iguais. O retorno estavel foi observado em 252,5 segundos totais (aproximadamente 72,5 segundos de cooldown). Tentativas anteriores com menor vazao real foram inconclusivas e nao sao usadas como prova de escala. A suite de observabilidade/carga passou com 44 testes. O checker de telemetria posterior confirmou novamente 18 paineis, mesma requisicao em log/trace e links dos datasources.

Relatorios regeneraveis: `fase3/oficina-infra-kubernetes/target/hpa-load-summary.json` e `target/kubernetes-post-hpa-telemetry.log`; targets ficam fora dos fontes versionados. O resultado e local e nao fecha testes de carga em homologacao/producao cloud.

## Instrumentacao local de Auth, banco e gateway concluida

A [extensao de componentes](oficina-infra-kubernetes/local/observability/kubernetes/COMPONENTS.md) acrescenta 12 paineis no dashboard `oficina-componentes`, separado dos 18 da API e oito de recursos Kubernetes. Auth HTTP possui metricas privadas de resultados/latencia, consulta ao banco e uptime, logs JSON seguros e SDK OpenTelemetry. PostgreSQL fornece apenas metricas operacionais, com role propria read-only, sem SELECT nas tabelas de negocio; nao coleta SQL logs, query samples, top queries ou planos. O gateway fornece metricas privadas, JSON no stdout e traces OTLP. Seus logs nao sao enviados ao Loki.

O checker real `target/components-final-check.log` passou: tres targets e 12 consultas com dados; mesma cadeia gateway -> Auth SERVER -> lookup DB CLIENT comprovada com trace ID e parent IDs, log Auth no Loki e stdout gateway correlacionados, privacidade conferida e `api_token_accepted=true`. O span DB e CLIENT da Auth, nao instrumentacao SERVER do PostgreSQL. Nenhum dado de autenticacao ou credencial faz parte desta documentacao.

Gates desta etapa: 72 testes da observabilidade, quatro testes dos wrappers, oito do helper Banco e 65 testes Maven da Auth aprovados. O CI remoto confirmado e do commit `6c4e956`, [execucao 49052297855](https://github.com/tatytur89/oficina_ddd/actions/runs/49052297855); essa execucao identifica a versao publicada naquele momento; consultar o CI pelo SHA da publicacao mais recente. Relatorios em target sao regeneraveis e nao acompanham os fontes.

Esta etapa fecha a pendencia de instrumentacao LOCAL de Auth/banco/gateway. Permanecem canais externos de notificacao, reconciliacao final de docs/diagramas, IaC e deploy validado em nuvem, aceite dos convites de avaliacao e ativacao de CD pelo owner. A Auth executada por HTTP nao comprova Lambda implantada; CI aprovado nao comprova CD opt-in executado.

## Validacao dos alertas locais

[Procedimento, evidencias e limites](oficina-infra-kubernetes/local/observability/kubernetes/ALERTS.md): cinco regras originais, sete cenarios/23 assercoes promtool e 89 testes offline aprovados. Entrega interna via Alertmanager/webhook; nenhum canal externo configurado. Quatro testes Java de emissao adicionais aprovados, sem envio de e-mail. O canario usa metricas sinteticas em Prometheus separado e preserva a janela de cinco minutos.

## Revisao documental concluida

Diagramas de componentes, observabilidade e ER revisados contra manifests/codigo/migrations. RFC/ADR e copias nos quatro projetos distinguem contexto original, implementacao local e alvo AWS. Foram verificados 162 links locais sem referencias quebradas. Esta revisao nao provisiona nuvem nem habilita CD.

## IaC da Auth e gateway preparada

Raizes cloud/function (Auth) e cloud/entry (infra Kubernetes) definem funcao Java21/alias/rede/IAM e HTTP API/VPC Link/ALB interno com TLS verificado. Segredo e lido em runtime, sem private key/credencial em Terraform/state/env. API fornece renderizador offline de TargetGroupBinding com cinco testes aprovados. Auth Java: 69 testes aprovados. Planos com provider mock nao chamam AWS e nao substituem IAM/rede/TLS/health checks reais.

Gates desta preparacao: 20 cenarios Terraform com AWS mockado e command=plan (oito Auth e 12 entrada), cinco testes do renderizador e 69 testes Java Auth aprovados. Validate/fmt e actionlint aprovados. Os checks foram incorporados ao CI raiz e aos workflows independentes; o resultado remoto deve ser consultado pelo SHA da nova publicacao.

## Deploy API cloud preparado

[Guia operacional](ATIVAR-CD-AWS.md) e raiz Terraform cloud/delivery implementados para ECR/OIDC/EKS com escopo por namespace. API possui renderizacao cloud, migrations imutaveis por SHA e pipeline opt-in com smoke do commit. 32 testes Python e oito planos Terraform mock aprovados; fmt/validate/actionlint passaram. Nenhuma role, environment, runner ou recurso AWS foi criado por esta etapa. O requisito de CD cloud continua parcial ate execucao real e orquestracao de infraestrutura/banco/Auth; ambientes homologacao/producao precisam ser provisionados e validados.

## Automacao Terraform dos componentes preparada

[Fluxos e bootstrap](CD-TERRAFORM-AWS.md): CI/CD independente preparado para infra Kubernetes/Banco/Auth, mais job cloud da API no projeto independente. No original, dispatch por stack apos CI. Planos destrutivos/import/moves e bootstrap sobre state historico sao recusados; Auth vincula/revalida o JAR CI por SHA. A comprovacao de CD permanece parcial: faltam configurar contas/roles/runners/environments, provisionar e executar os fluxos reais. Os quatro repositorios remotos ja foram publicados; os convites de avaliacao aguardam aceite.

## Publicacao Git concluida

[Registro dos repositorios e PRs](REPOSITORIOS-FASE3.md). Os quatro repositorios publicos e suas protecoes foram verificados; os checks de CI das publicacoes passaram. Resta o aceite dos convites soat-architecture para confirmar colaboracao efetiva. Esta entrega Git nao provisiona recursos AWS.
