# Fase 3 — projetos e execucao local

Consulte a [matriz de requisitos, evidencias e pendencias](REQUISITOS-E-ENTREGA.md) e os [diagramas atuais e de arquitetura alvo](oficina-api/docs/diagramas/README.md).

Os fontes atuais estao organizados em quatro projetos independentes, publicados juntos na branch `isac` do repositorio original. Os arquivos da raiz do repositorio conservam a Fase 2. Esta organizacao em diretorios ainda nao substitui a entrega dos quatro repositorios remotos exigida na Fase 3.

| Projeto | Responsabilidade | Instrucoes |
|---|---|---|
| `oficina-api` | Dominio, REST/JWT, autorizacao, migracoes, historico e metricas de OS | [README](oficina-api/README.md) |
| `oficina-auth` | Function Java de CPF/JWT, JWKS, adaptador Lambda e HTTP local | [README](oficina-auth/README.md) |
| `oficina-infra-kubernetes` | Terraform do cluster/rede/addons, gateway e observabilidade local | [README](oficina-infra-kubernetes/README.md) |
| `oficina-infra-database` | PostgreSQL/RDS, armazenamento e provisionamento do leitor restrito | [README](oficina-infra-database/README.md) |

## Validacoes realizadas

- API: suite completa atual com 542 testes, 539 aprovados e tres opt-in ignorados, com gate de cobertura aprovado. Regressao PostgreSQL atual: 43 testes aprovados em seis classes, incluindo media por OS/status.
- Autenticacao: Maven verify aprovado; gates Python de release, integridade e formato OCI aprovados.
- Observabilidade: Compose e Kubernetes com 18 paineis, 15 consultas Prometheus e cinco regras de alerta saudaveis. No Kubernetes, cinco Deployments de observabilidade Ready e dois Pods API Ready com coletor de logs; log JSON e trace da mesma requisicao confirmados no Loki/Tempo. Reaplicacao preservou o Secret Grafana. A suite de observabilidade tem 44 testes aprovados. Ver [telemetria Kubernetes](oficina-infra-kubernetes/local/observability/kubernetes/TELEMETRY.md). Metricas de nodes/pods, instrumentacao de Auth/banco/gateway, carga nos ambientes de nuvem permanecem pendentes.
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

CI confirmado para `eaca339`: [execucao 48979778666](https://github.com/tatytur89/oficina_ddd/actions/runs/48979778666) aprovada. CD local segue opt-in, dependente do owner e do runner configurado.

Carga HPA local validada ([procedimento](oficina-infra-kubernetes/local/observability/kubernetes/HPA.md)): limite configurado 400 RPS, 24 workers, 180 segundos; vazao efetiva 308,63 RPS, 55.553 GETs HTTP 200 e zero erros. CPU atingiu 82% e o HPA escalou autonomamente 2 -> 3 -> 2 Pods Ready, sem alterar spec, imagem ou template. Retorno estavel registrado em 252,5 segundos totais, aproximadamente 72,5 segundos apos a carga. A verificacao completa de telemetria posterior tambem passou. Isso nao comprova capacidade ou escala dos futuros ambientes cloud.

A evidencia de CI acima refere-se ao ultimo commit publicado. O codigo e a execucao de carga HPA desta revisao foram validados localmente; o commit correspondente ainda precisa passar pelo CI apos publicacao.
