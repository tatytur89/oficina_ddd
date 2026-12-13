# Entrega cloud de infraestrutura, banco e Auth

Os tres projetos possuem helper independente `scripts/deploy_cloud_terraform.py` e workflow reutilizavel `cloud-terraform.yml`. As copias sao autocontidas para exportacao dos repositorios; nenhuma importa caminhos de outro projeto. Esta preparacao nao executou Terraform apply na AWS.

## Fluxos preparados

| Projeto | Stack | Raiz | Chave S3 por ambiente |
| --- | --- | --- | --- |
| Infra Kubernetes | platform | cloud/platform | oficina/dev/platform.tfstate |
| Infra Kubernetes | addons | cloud/addons | oficina/dev/addons.tfstate |
| Infra Kubernetes | entry | cloud/entry | oficina/dev/entry.tfstate |
| Infra Kubernetes | delivery | cloud/delivery | oficina/dev/delivery.tfstate |
| Banco | database | cloud/database | oficina/dev/database.tfstate |
| Auth | auth | cloud/function | oficina/dev/auth.tfstate |

Prod troca somente o segmento dev por prod. Bucket, conta, regiao, role e variaveis pertencem ao ambiente aprovado. No repositorio original, executar o workflow raiz em `isac` com `cloud_environment=dev|prod` e `cloud_stack` escolhido. Isso entrega apenas aquela stack, apos o CI dos quatro componentes; nao inicia simultaneamente o deploy da API. `none` nao entrega Terraform.

Quando os quatro projetos forem publicados separadamente, os workflows internos entregam automaticamente `dev` em homologacao e `main` em producao, depois dos respectivos gates CI. Infra Kubernetes encadeia plataforma -> addons -> delivery -> entrada, sem execucao paralela dessas dependencias; primeiro bootstrap exige dispatch de uma stack por vez. O job Auth baixa o release da mesma execucao e SHA, sem recompilar ou receber caminho/hash do JAR por configuracao livre. A API tambem possui job AWS independente, depois do pacote validado.

## Bootstrap e ordem

Um operador autorizado prepara previamente backend S3, provider OIDC compartilhado e roles Terraform por stack/ambiente. Estas roles sao distintas da role restrita de entrega da API; nao se autoprovem nem recebem AdministratorAccess deste workflow. A role da plataforma precisa de permissoes limitadas aos recursos/rede/EKS/IAM do projeto; Banco a RDS/rede propria; Auth a Lambda/IAM de execucao/PassRole especifico; entrada a ALB/API Gateway/permissoes Lambda especificas. Addons exige acesso Kubernetes apropriado aos CRDs/kube-system. Revisar policies e escopos antes de habilitar execucao.

Ordem inicial: plataforma -> delivery/addons/banco -> namespaces, credenciais e migrations SQL/leitor/Auth secret/CA -> Auth -> entrada -> API/TargetGroupBinding. Delivery pode existir antes dos namespaces, mas sua role nao os cria. Bootstrap SQL e valores dos Secrets permanecem operacoes privadas, fora do Terraform e Git.

Os outputs nao secretos de cada entrega aprovada devem alimentar as configuracoes dos consumidores. Nao consumir HEAD de outro repo nem state copiado. Locks S3 sao por state; concurrency GitHub e por repo/root/ambiente. Isso nao serializa automaticamente dependencias entre quatro repositorios: coordenar promocao e atualizacao dos contratos antes de executar consumidores.

## Configuracao e identidade

Criar GitHub Environment `oficina-terraform-STACK-dev` e equivalente prod. Restringir branches: `isac` no original; `dev`/`main` nos repos independentes, com revisao de producao. Trust OIDC deve usar `StringEquals` para audiencia STS e subject exato do repo/environment, incluindo IDs imutaveis quando aplicavel. Nao publicar JWTs ou usar credenciais AWS permanentes.

Cada Environment fornece `AWS_ROLE_ARN`, `AWS_ACCOUNT_ID`, `AWS_REGION` e `CLOUD_TERRAFORM_CONFIG`. Role esperada: `arn:aws:iam::CONTA:role/PROJETO-dev-github-terraform-STACK`, com sessao maxima de pelo menos duas horas. `variables.project_name` (quando existente) e `cluster_name` precisam corresponder ao projeto/ambiente da role. Para addons, o nome do cluster identifica o ambiente; Auth usa a variavel Terraform `region`, e nao `aws_region`.

O owner habilita a variavel de repositorio `AWS_TERRAFORM_CD_ENABLED=true` somente depois do bootstrap. Runner confiavel: `self-hosted`, `Linux`, `X64`, `oficina-cloud`, AWS CLI v2, Python 3.12 e acesso aos endpoints necessarios, incluindo EKS privado para addons. Terraform 1.17.1 e instalado pelo workflow. Nenhuma flag, role ou runner foi configurado por esta etapa.

## Backend e plano

O helper aceita somente bucket/key/region/encrypt/use_lockfile no backend. Exige conta proprietaria esperada, bloqueio publico completo, criptografia e versionamento S3. A role precisa ler essas configuracoes e listar o prefixo aprovado. Estado/lock precisam de permissoes S3 limitadas a suas chaves; bootstrap tambem precisa `s3:ListBucketVersions`. Para SSE-KMS, conceder acesso somente a CMK do backend.

State ausente e recusado normalmente. Primeiro uso exige dispatch explicito com `terraform_bootstrap=true` no original ou `bootstrap_state=true` no projeto independente. Mesmo assim, qualquer versao historica ou delete marker da chave impede bootstrap: restaurar/inventariar state existente, nunca iniciar outro sobre recursos orfaos. Nao usar essa opcao para migrar/reorganizar state.

Checkout deve estar limpo no root e scripts, HEAD igual ao SHA validado e workspace default. Overrides `TF_VAR_*`, `TF_CLI_ARGS*`, TF_DATA_DIR e arquivos automaticos de tfvars sao recusados. O helper gera varfile/backend temporarios, inicializa sem migrate/reconfigure e aplica somente o plano salvo na mesma execucao. Revalida hashes de fontes, plano, inputs, commit e bytes do JAR Auth antes de apply.

Planos com delete, replacement, forget, import, moved address ou mudancas adiadas sao recusados. Isso nao comprova que qualquer update IAM/rede seja seguro: revisar os fontes/PR e proteger o Environment continua necessario. Alteracoes destrutivas planejadas exigem procedimento separado do helper; nao adicionar flags destroy/target/replace para contornar o bloqueio.

Nenhum plano binario/JSON, state, backend ou tfvars e publicado. Relatorios `target/cloud-terraform-STACK-summary.json` contem somente stack, ambiente, commit, hashes e contagens de acoes. Erros nativos e inputs nao sao impressos. Os arquivos temporarios ficam no RUNNER_TEMP e o workflow nao solicita valores de segredo.

## Validacao

Os testes locais simulam AWS/Terraform e validam bloqueios de state historico, identidade, plano adulterado/destrutivo, checkout alterado e exportacao do JAR. Nao criam recursos. Faltam configurar os acessos reais, executar os applies e comprovar CD/ambientes na AWS. [Entrega da API](ATIVAR-CD-AWS.md) e [matriz do edital](REQUISITOS-E-ENTREGA.md).

Validacoes desta etapa: suites Python Infra Kubernetes 16/16, Banco 20/20 e Auth 30/30 aprovadas, incluindo os 12 cenarios comuns do helper e sete testes novos do exportador Auth. Workflows raiz e independentes passaram no actionlint. Essas contagens incluem repeticao do mesmo contrato nas copias independentes, nao cenarios exclusivos adicionais.
