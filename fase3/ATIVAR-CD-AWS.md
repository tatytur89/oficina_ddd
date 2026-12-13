# Preparar a entrega da API na AWS

O workflow raiz prepara entrega da API em EKS com credenciais temporarias OIDC. Esta implementacao foi validada offline; nao provisionou AWS nem executou CD cloud. O ultimo CI confirmado antes desta publicacao e [4e56291](https://github.com/tatytur89/oficina_ddd/actions/runs/49055065323), aprovado. O deploy local continua com sua flag e runner proprios.

## Recursos e acesso que precisam existir

1. Plataforma/rede/EKS, addons/metrics-server/TargetGroupBinding, RDS, schema e leitores, Auth Lambda e entrada HTTP API/VPC Link/ALB interno, com configuracoes separadas dev/prod.
2. Um operador autorizado aplica a raiz [cloud/delivery](oficina-infra-kubernetes/cloud/delivery/README.md) em estado separado por ambiente. Ela prepara ECR imutavel, role OIDC e acesso EKS ao namespace `oficina-dev` ou `oficina-prod`. Consome um provider GitHub OIDC existente, sem criar outro compartilhado. A role de deploy nao aplica Terraform, cria IAM, bootstrap de Secrets ou namespaces.
3. GitHub Environments `oficina-cloud-dev` e `oficina-cloud-prod`, restritos a `isac`; exigir revisao de producao e proteger alteracoes de workflow. A trust policy verifica `aud=sts.amazonaws.com` e subject **exato** do repositorio/ambiente. Confirmar o formato legacy ou com IDs imutaveis do repositorio antes do apply; nao registrar/imprimir o JWT OIDC. Environment substitui o nome da branch no subject, portanto as restricoes de branch no GitHub sao necessarias.
4. Runner confiavel com labels `self-hosted`, `Linux`, `X64`, `oficina-cloud`, registrado pelo owner. Deve acessar o endpoint EKS autorizado, ECR, STS, GitHub/artifacts e gateway HTTPS. A plataforma restringe CIDRs do EKS; runner hospedado comum nao recebe acesso automaticamente. Nao abrir o endpoint EKS a `0.0.0.0/0` para contornar isso.
5. Runner com AWS CLI v2, Python 3.12, Docker Linux com API 1.46+ e suporte `docker push --platform linux/amd64`, espaco para o pacote validado e runner Actions compativel com Node24. Kubectl e instalado pelo workflow. Nodes precisam conseguir puxar a imagem ECR; a role do job nao substitui a identidade dos nodes.

O [escopo EKS por namespace](https://docs.aws.amazon.com/eks/latest/userguide/access-policies.html) limita o acesso da role a um namespace; AmazonEKSAdminPolicy inclui administracao e leitura de Secrets desse namespace. Usar um namespace exclusivo. Nao conceder cluster-admin ou permissoes IAM adicionais para este job.

## Bootstrap por operador

Criar previamente o namespace correto e um ConfigMap imutavel `api-cloud-owner`, no mesmo namespace, com labels `app.kubernetes.io/part-of=oficina-ddd` e `oficina.fiap.cloud/environment=dev` (ou prod). Seu campo `data` deve conter **somente**:

```json
{
  "cluster_arn": "arn:aws:eks:sa-east-1:123456789012:cluster/oficina-ddd-dev",
  "vpc_id": "vpc-0123456789abcdef0",
  "environment": "dev"
}
```

Exemplo ficticio, nao pronto para apply. O job confere esse contrato contra STS/EKS/VPC reais antes de qualquer publicacao ou migracao. Nao cria/adota namespaces ou altera o kubeconfig padrao do runner.

Preparar tambem:

- Secret `api-runtime`: `SPRING_DATASOURCE_USERNAME`, `SPRING_DATASOURCE_PASSWORD`, `ADMIN_USER`, `ADMIN_PASSWORD`, `JWT_SECRET`. Usuario PostgreSQL da aplicacao com permissoes operacionais necessarias; sem papel de migracao. Senhas e chave ADMIN fortes, distintas por ambiente.
- Secret `api-migration`: `PGUSER`, `PGPASSWORD`, credencial de schema/migracao separada da aplicacao.
- ConfigMap publico indicado por `database.ca_config_map`, com `root.crt` contendo a CA PEM confiavel do RDS. API JDBC e Job PostgreSQL verificam certificado e hostname. Instalar CA confiavel; nao desabilitar TLS.

Criar/rotacionar os valores por processo privado aprovado. Nao colocar credenciais em Git, na configuracao abaixo ou em artefatos de workflow. Alterar Secrets existentes nao reinicia automaticamente os Pods; planejar redeploy/rotacao e rollback operacional.

## Configuracao GitHub e gatilhos

Em cada GitHub Environment, cadastrar as variaveis nao secretas `AWS_ROLE_ARN`, `AWS_ACCOUNT_ID`, `AWS_REGION` e `CLOUD_DEPLOY_CONFIG`. Esta ultima recebe JSON conforme o [exemplo ficticio](oficina-api/k8s/cloud/delivery-config.example.json), preenchido com outputs aprovados da plataforma/entrada/delivery e banco. O helper exige correspondencia de projeto/ambiente entre cluster, role, ECR, RDS e target group; o JWKS usa HTTPS no gateway da mesma regiao, stage `$default`. Dominios customizados nao fazem parte desse contrato inicial.

Somente depois dos prerequisitos validados, o owner pode configurar a variavel de **repositorio** `AWS_CD_ENABLED=true`. Esta etapa nao habilitou essa flag, registrou runner ou alterou permissoes no GitHub.

- Push em `isac`: CI valida os quatro componentes; se a flag estiver ativa, entrega API em dev.
- Workflow dispatch em `isac`, `cloud_environment=dev`: entrega dev apos CI.
- Workflow dispatch em `isac`, `cloud_environment=prod`: entrega prod apos CI e regras de aprovacao do Environment. Conferir previamente a homologacao do mesmo commit.
- Dispatch `none`, PRs ou outras branches: nao entregam na nuvem.

O job precisa do sucesso de toda a matriz. Baixa o artefato API do **mesmo run/SHA**, sem rebuild no runner de deploy. Sem flags/runner/conta configurados o job fica ignorado ou aguardando runner, o que nao comprova CD executado. Os workflows internos dos projetos incluem CI/CD independente; no repositorio original, o workflow raiz orquestra as entregas.

## Ordem e verificacoes do deploy

1. Validacao offline de configuracao, checksums do pacote, imagem/commit e migrations; nenhuma credencial e solicitada nessa fase.
2. OIDC restrito a conta/role esperadas. STS confirma a role, EKS confirma ARN/status/VPC; kubeconfig novo e explicito. Bootstrap owner, nomes de chaves dos Secrets, CA e ownership dos recursos sao conferidos. Nenhum valor de Secret e impresso ou gravado em manifesto.
3. Dry-run no servidor valida os recursos namespaced. Publicacao ECR usa tag imutavel baseada em commit + hash de configuracao Docker; deploy usa digest retornado pelo ECR. Verifica o hash do manifest remoto e a configuracao Docker vinculada ao pacote CI. Reexecucao so reutiliza imagem com a mesma identidade.
4. ConfigMap SQL imutavel e Job PostgreSQL 16 fixado por digest, com TLS, sem root/token Kubernetes e credencial separada. O nome inclui commit/bundle/configuracao; Job existente precisa corresponder aos campos geridos, mesmo se estiver Complete. Checksum/historico/advisory lock do migrador existente sao preservados. Falha/timeout impede o rollout.
5. API com perfil `aws`, dois Pods, HPA 2..5/CPU70, probes management9090 interno, Service ClusterIP, referencias explicitas de Secrets e CA. Depois do rollout, aplica TargetGroupBinding e consulta GET `/api/v1/info` pelo gateway ate confirmar o commit.

O relatorio `oficina-api/target/cloud-api-rollout.json` contem somente commit, ambiente, ARN do cluster, digest e Job; e o unico arquivo publicado pelo job cloud. Nao publica kubeconfig, plano/state, logs SQL ou configuracao privada. Falha nao aciona destroy ou rollback automatico de schema; migracoes devem ser aditivas e compativeis com a versao ainda em execucao. Revisar logs protegidos no ambiente se houver falha. Jobs terminados expiram apos uma hora; ConfigMaps de migracao devem ter retencao revisada pelo operador sem remover evidencias necessarias.

## Validacoes desta preparacao

32 testes Python aprovados para renderizacao, isolamento, checksums, falhas de migracao, reutilizacao segura e fluxo de deploy simulado. Oito planos Terraform com AWS mockado aprovados, alem de fmt/validate e actionlint. Nao houve chamadas de deploy AWS. Estes checks nao comprovam trust OIDC aplicada, rede/TLS reais, imagem puxada pelo EKS ou cold start Lambda.

Ainda falta executar o bootstrap/provisionamento e a entrega real, executar os applies cloud ja preparados da plataforma/banco/Auth/entrada quando houver conta autorizada, validar observabilidade cloud e os fluxos autenticados/carga em homologacao/producao. A API entregue por este job nao implanta os outros tres componentes automaticamente.

Referencias: [OIDC AWS no GitHub](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws), [configuracao da acao OIDC](https://github.com/aws-actions/configure-aws-credentials), [push de plataforma especifica Docker](https://docs.docker.com/reference/cli/docker/image/push/).

Os workflows independentes dos quatro projetos agora incluem CD cloud. No original, o workflow raiz continua orquestrando entregas; em quatro repos remotos, configurar trust/flags e coordenar contratos por ambiente. [Guia dos applies Terraform](CD-TERRAFORM-AWS.md).
