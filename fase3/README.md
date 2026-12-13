# Fase 3 — projetos e execucao local

[Arquitetura atual, responsabilidades e limites](ARQUITETURA-ATUAL.md).

Consulte a [matriz de requisitos, evidencias e pendencias](REQUISITOS-E-ENTREGA.md) e os [diagramas atuais e de arquitetura alvo](oficina-api/docs/diagramas/README.md).

Os quatro projetos possuem [repositorios publicos independentes](REPOSITORIOS-FASE3.md) em isac-C-S, publicados por PR e com main protegida. Esta branch isac conserva a visao integrada; os arquivos da raiz preservam a Fase 2. Convites de colaboracao para soat-architecture foram enviados e aguardam aceite.

| Projeto | Responsabilidade | Instrucoes |
|---|---|---|
| `oficina-api` | Dominio, REST/JWT, autorizacao, migracoes, historico e metricas de OS | [README](oficina-api/README.md) |
| `oficina-auth` | Function Java de CPF/JWT, JWKS, adaptador Lambda e HTTP local | [README](oficina-auth/README.md) |
| `oficina-infra-kubernetes` | Terraform do cluster/rede/addons, gateway e observabilidade local | [README](oficina-infra-kubernetes/README.md) |
| `oficina-infra-database` | PostgreSQL/RDS, armazenamento e provisionamento do leitor restrito | [README](oficina-infra-database/README.md) |

## Validacoes realizadas

- API: suite completa atual com 546 testes, 543 aprovados e tres opt-in ignorados, com gate de cobertura aprovado. Regressao PostgreSQL atual: 43 testes aprovados em seis classes, incluindo media por OS/status.
- Autenticacao: Maven verify aprovado; gates Python de release, integridade e formato OCI aprovados.
- Observabilidade: 18 paineis da aplicacao e oito paineis adicionais de recursos Kubernetes. Coleta TLS autenticada nos dois nodes, com CPU/memoria de 10 Pods Ready da Fase 3 e 13 containers verificados. Logs e traces da mesma requisicao API confirmados no Loki/Tempo; suite atual de 89 testes de observabilidade aprovada. Ver [recursos Kubernetes](oficina-infra-kubernetes/local/observability/kubernetes/RESOURCES.md). Instrumentacao local de Auth/banco/gateway foi concluida na extensao de componentes; validacoes em nuvem permanecem pendentes.
- Kubernetes: cluster separado com dois nodes, PostgreSQL, Job de migracao, Auth, API, gateway e HPA 2..5. Foram aprovadas 33 verificacoes HTTP, alem do verificador de ownership, imagens, migracoes, autorizacao e metricas.
- Entrega local: pacotes reais API/Auth identificados como snapshots de fontes, com checksums e imagem verificados antes do rollout. Os quatro workflows separados passaram no lint; planos finais da infraestrutura local apresentaram cinco recursos sem mudancas.

Essas evidencias sao de execucao local, nao de deploy em nuvem. A Function foi executada pelo adaptador HTTP no laboratorio; isso nao comprova uma Lambda provisionada na AWS. Os arquivos gerados em `target/`, states, configuracoes privadas e chaves nao acompanham os fontes.

## Comecar

Para testar apenas a API, entrar em `fase3/oficina-api` e seguir seu README (Java 21, Python e Docker). O Compose cria um laboratorio separado; as configuracoes de credenciais sao geradas localmente. A integracao completa segue a ordem plataforma → banco → migracoes da API → leitor restrito/Auth → API e gateway. Ver [Kubernetes integrado](oficina-api/k8s/fase3/README.md).

Nao copiar state, kubeconfig ou arquivos `.generated` de outro checkout. Os helpers de infraestrutura verificam propriedade e recusam adotar clusters existentes. Uma instalacao local ja criada continua pertencendo ao seu root persistente original; mudar o caminho dos fontes nao migra essa instalacao.

## CI/CD nesta publicacao

O workflow `Fase 3 CI e CD local` na raiz do repositorio valida os quatro projetos em push da branch `isac`, PR para `isac`/`dev`/`main` e por acionamento manual, em runners hospedados. Os workflows dentro dos projetos ficam prontos para os futuros repositorios separados; GitHub nao executa automaticamente arquivos de workflow aninhados nesses diretorios.

Depois dos testes e da validacao das releases, o CI publica os artifacts API/Auth vinculados ao SHA completo. No wrapper atual, isso ocorre somente em push ou acionamento manual na `isac`; PR nao publica release de entrega nem executa CD.

O job local depende do sucesso dos quatro componentes, da variavel de repositorio `LOCAL_CD_ENABLED=true` e de um runner Windows privado com labels `self-hosted`, `Windows`, `X64`, `oficina-fase3`. O responsavel pelo repositorio precisa registrar/autorizar o runner e habilitar a variavel. Estes arquivos nao fazem essa ativacao, e CD ignorado ou aguardando runner nao comprova deploy.

O processo do runner deve possuir os quatro inputs de maquina: `OFICINA_LOCAL_PLATFORM_CONFIG`, `OFICINA_LOCAL_DATABASE_CONFIG`, `OFICINA_LOCAL_API_CONFIG` e `OFICINA_LOCAL_AUTH_CONFIG`. Cada valor aponta para seu JSON privado absoluto, com paths/ACLs conforme [API](oficina-api/docs/cd-local.md), [Auth](oficina-auth/docs/ci-cd-local.md), [plataforma](oficina-infra-kubernetes/docs/cd-local.md) e [banco](oficina-infra-database/docs/cd-local.md). States, roots persistentes, kubeconfig, chaves e credenciais ficam fora do checkout do runner e dos artifacts.

A entrega baixa exatamente as duas releases da mesma execucao/SHA e valida ambas offline antes de ler configuracoes privadas. A ordem e: plataforma existente -> banco existente -> migracoes da API -> Auth -> rollout da API. As migracoes usam o mesmo pacote validado da release; uma falha interrompe os passos seguintes. O CD nao cria nem adota um laboratorio, e a execucao e serializada sem cancelar um apply/rollout em andamento. Somente o relatorio de rollout da API pode ser publicado como evidencia; nao sao publicados states, configuracoes ou arquivos de credenciais.

Proteger a branch e revisar codigo/workflows antes de permitir sua execucao em runner privado. O wrapper desta publicacao entrega somente a `isac` ao laboratorio local. Os workflows internos dos futuros repositorios usam `dev`/`main`, tambem dependentes de configuracao do responsavel. Nenhum desses fluxos locais substitui homologacao/producao isoladas em nuvem.

## Pendencias de entrega

Publicar os quatro repositorios remotos separados, configurar protecoes de branches e acesso de avaliacao, ativar e executar os pipelines remotos, provisionar/validar os ambientes de nuvem e completar os materiais finais exigidos no edital. A publicacao nesta branch disponibiliza o codigo atual sem afirmar que essas etapas externas ja foram realizadas.

CI confirmado para `6c4e956`: [execucao 49052297855](https://github.com/tatytur89/oficina_ddd/actions/runs/49052297855) aprovada. CD local segue opt-in, dependente do owner e do runner configurado.

Carga HPA local validada ([procedimento](oficina-infra-kubernetes/local/observability/kubernetes/HPA.md)): limite configurado 400 RPS, 24 workers, 180 segundos; vazao efetiva 308,63 RPS, 55.553 GETs HTTP 200 e zero erros. CPU atingiu 82% e o HPA escalou autonomamente 2 -> 3 -> 2 Pods Ready, sem alterar spec, imagem ou template. Retorno estavel registrado em 252,5 segundos totais, aproximadamente 72,5 segundos apos a carga. A verificacao completa de telemetria posterior tambem passou. Isso nao comprova capacidade ou escala dos futuros ambientes cloud.

O resultado do CI de cada publicacao deve ser consultado pelo SHA correspondente; o registro acima identifica uma execucao concluida.

## Instrumentacao local de Auth, banco e gateway concluida

A [extensao de componentes](oficina-infra-kubernetes/local/observability/kubernetes/COMPONENTS.md) acrescenta 12 paineis no dashboard `oficina-componentes`, separado dos 18 da API e oito de recursos Kubernetes. Auth HTTP possui metricas privadas de resultados/latencia, consulta ao banco e uptime, logs JSON seguros e SDK OpenTelemetry. PostgreSQL fornece apenas metricas operacionais, com role propria read-only, sem SELECT nas tabelas de negocio; nao coleta SQL logs, query samples, top queries ou planos. O gateway fornece metricas privadas, JSON no stdout e traces OTLP. Seus logs nao sao enviados ao Loki.

O checker real `target/components-final-check.log` passou: tres targets e 12 consultas com dados; mesma cadeia gateway -> Auth SERVER -> lookup DB CLIENT comprovada com trace ID e parent IDs, log Auth no Loki e stdout gateway correlacionados, privacidade conferida e `api_token_accepted=true`. O span DB e CLIENT da Auth, nao instrumentacao SERVER do PostgreSQL. Nenhum dado de autenticacao ou credencial faz parte desta documentacao.

Gates desta etapa: 72 testes da observabilidade, quatro testes dos wrappers, oito do helper Banco e 65 testes Maven da Auth aprovados. O CI remoto confirmado e do commit `6c4e956`, [execucao 49052297855](https://github.com/tatytur89/oficina_ddd/actions/runs/49052297855); essa execucao identifica a versao publicada naquele momento; consultar o CI pelo SHA da publicacao mais recente. Relatorios em target sao regeneraveis e nao acompanham os fontes.

Esta etapa fecha a pendencia de instrumentacao LOCAL de Auth/banco/gateway. Permanecem canais externos de notificacao, reconciliacao final de docs/diagramas, IaC e deploy validado em nuvem, quatro repositorios remotos e ativacao de CD pelo owner. A Auth executada por HTTP nao comprova Lambda implantada; CI aprovado nao comprova CD opt-in executado.

## Validacao dos alertas locais

[Procedimento, evidencias e limites](oficina-infra-kubernetes/local/observability/kubernetes/ALERTS.md): cinco regras originais, sete cenarios/23 assercoes promtool e 89 testes offline aprovados. Entrega interna via Alertmanager/webhook; nenhum canal externo configurado. Quatro testes Java de emissao adicionais aprovados, sem envio de e-mail. O canario usa metricas sinteticas em Prometheus separado e preserva a janela de cinco minutos.

## Preparacao da Auth e entrada AWS

Fontes Terraform da [Auth Lambda](oficina-auth/cloud/function/README.md) e [HTTP API/VPC Link/ALB interno](oficina-infra-kubernetes/cloud/entry/README.md) implementados com testes AWS simulados. O adaptador Lambda carrega segredos somente em runtime; as configuracoes locais continuam separadas. Nenhum apply AWS foi executado. Permanecem overlay/CD/OIDC de nuvem, bootstrap real, observabilidade e smoke em homologacao/producao.

## API cloud e OIDC preparados

[Guia de ativacao AWS](ATIVAR-CD-AWS.md): manifests cloud isolados, migracoes por pacote validado, ECR por digest e entrega EKS via credenciais OIDC temporarias. A raiz cloud/delivery prepara role/registro/acesso restritos; nao foi aplicada. Workflow opt-in na isac, com ambiente dev/prod e runner Linux privado. Gates locais: 32 testes Python e oito planos Terraform mock aprovados. Nenhum CD AWS executado; bootstrap e provisao reais permanecem pendentes.

## Pipelines dos demais componentes

[CD Terraform AWS](CD-TERRAFORM-AWS.md) preparado para plataforma, addons, banco, Auth, entrada e identidade de entrega. Os workflows independentes possuem gatilhos dev/main; o original isac permite dispatch por stack, apos CI. Nenhuma role/flag foi ativada ou infraestrutura provisionada.

## Organizacao Git publicada

[Links e comprovacao das protecoes](REPOSITORIOS-FASE3.md): quatro repositorios publicos, main protegida por PR/CI e branches dev criadas. Checks de publicacao aprovados. Convites soat-architecture pendentes de aceite; nenhum deploy AWS foi ativado.
