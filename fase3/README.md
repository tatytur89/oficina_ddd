# Fase 3 — projetos e execucao local

Os fontes atuais estao organizados em quatro projetos independentes, publicados juntos na branch `isac` do repositorio original. Os arquivos da raiz do repositorio conservam a Fase 2. Esta organizacao em diretorios ainda nao substitui a entrega dos quatro repositorios remotos exigida na Fase 3.

| Projeto | Responsabilidade | Instrucoes |
|---|---|---|
| `oficina-api` | Dominio, REST/JWT, autorizacao, migracoes, historico e metricas de OS | [README](oficina-api/README.md) |
| `oficina-auth` | Function Java de CPF/JWT, JWKS, adaptador Lambda e HTTP local | [README](oficina-auth/README.md) |
| `oficina-infra-kubernetes` | Terraform do cluster/rede/addons, gateway e observabilidade local | [README](oficina-infra-kubernetes/README.md) |
| `oficina-infra-database` | PostgreSQL/RDS, armazenamento e provisionamento do leitor restrito | [README](oficina-infra-database/README.md) |

## Validacoes realizadas

- API: 532 testes aprovados e tres opt-in ignorados na suite completa; posteriormente sete testes do validador JWT aprovados para o host Kubernetes. Regressao PostgreSQL: 41 testes aprovados, incluindo concorrencia de estoque e historico transacional.
- Autenticacao: Maven verify aprovado; gates Python de release, integridade e formato OCI aprovados.
- Observabilidade: 16 paineis e cinco alertas; logs e traces da mesma requisicao correlacionados. Alertas de OS demorada e indisponibilidade dispararam e recuperaram no laboratorio.
- Kubernetes: cluster separado com dois nodes, PostgreSQL, Job de migracao, Auth, API, gateway e HPA 2..5. Foram aprovadas 33 verificacoes HTTP, alem do verificador de ownership, imagens, migracoes, autorizacao e metricas.
- Entrega local: pacotes reais API/Auth identificados como snapshots de fontes, com checksums e imagem verificados antes do rollout. Os quatro workflows separados passaram no lint; planos finais da infraestrutura local apresentaram cinco recursos sem mudancas.

Essas evidencias sao de execucao local, nao de deploy em nuvem. A Function foi executada pelo adaptador HTTP no laboratorio; isso nao comprova uma Lambda provisionada na AWS. Os arquivos gerados em `target/`, states, configuracoes privadas e chaves nao acompanham os fontes.

## Comecar

Para testar apenas a API, entrar em `fase3/oficina-api` e seguir seu README (Java 21, Python e Docker). O Compose cria um laboratorio separado; as configuracoes de credenciais sao geradas localmente. A integracao completa segue a ordem plataforma → banco → migracoes da API → leitor restrito/Auth → API e gateway. Ver [Kubernetes integrado](oficina-api/k8s/fase3/README.md).

Nao copiar state, kubeconfig ou arquivos `.generated` de outro checkout. Os helpers de infraestrutura verificam propriedade e recusam adotar clusters existentes. Uma instalacao local ja criada continua pertencendo ao seu root persistente original; mudar o caminho dos fontes nao migra essa instalacao.

## CI/CD nesta publicacao

O workflow `Fase 3 CI` na raiz do repositorio valida os quatro projetos em push/PR da branch `isac` e por acionamento manual, em runners hospedados. Os workflows dentro dos projetos ficam prontos para os futuros repositorios separados; GitHub nao executa automaticamente arquivos de workflow aninhados nesses diretorios.

O CD local opt-in dos projetos exige runner Windows privado e os arquivos de configuracao externos descritos em [API](oficina-api/docs/cd-local.md), [Auth](oficina-auth/docs/ci-cd-local.md), [plataforma](oficina-infra-kubernetes/docs/cd-local.md) e [banco](oficina-infra-database/docs/cd-local.md). Nenhuma configuracao de runner e ativada por este commit. `dev` e `main` desses workflows apontam para o mesmo laboratorio local, nao para homologacao/producao isoladas.

## Pendencias de entrega

Publicar os quatro repositorios remotos separados, configurar protecoes de branches e acesso de avaliacao, ativar e executar os pipelines remotos, provisionar/validar os ambientes de nuvem e completar os materiais finais exigidos no edital. A publicacao nesta branch disponibiliza o codigo atual sem afirmar que essas etapas externas ja foram realizadas.
