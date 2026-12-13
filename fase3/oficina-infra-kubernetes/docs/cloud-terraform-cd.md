# CI/CD Terraform cloud preparado

O workflow CI chama `.github/workflows/cloud-terraform.yml` depois dos gates, com entrega automatica dev/main quando AWS_TERRAFORM_CD_ENABLED estiver ativa. No repositorio original os fontes estao sob fase3 e a entrega usa dispatch do workflow raiz na isac. Nenhum apply AWS foi realizado nesta preparacao.

O owner deve configurar runner Linux oficina-cloud, backend S3 privado/versionado, roles OIDC por stack/ambiente e GitHub Environments oficina-terraform-STACK-dev/prod com branches protegidas. Variaveis: AWS_ROLE_ARN, AWS_ACCOUNT_ID, AWS_REGION e CLOUD_TERRAFORM_CONFIG. Roles Terraform sao separadas da role ECR/API; trust exige audiencia STS e subject exato do repo/environment. A sessao solicitada e de duas horas. Conta/region/projeto/ambiente devem corresponder.

Exemplo ficticio e incompleto de CLOUD_TERRAFORM_CONFIG (adicionar as variaveis reais declaradas na raiz, somente referencias nao secretas):

```json
{
  "component": "oficina-infra-kubernetes",
  "stack": "platform",
  "environment": "dev",
  "aws_region": "sa-east-1",
  "aws_account_id": "123456789012",
  "role_arn": "arn:aws:iam::123456789012:role/oficina-ddd-dev-github-terraform-platform",
  "backend": {
    "bucket": "replace-approved-private-state",
    "key": "oficina/dev/platform.tfstate",
    "region": "sa-east-1",
    "encrypt": true,
    "use_lockfile": true
  },
  "variables": {
    "aws_region": "sa-east-1",
    "environment": "dev",
    "project_name": "oficina-ddd"
  }
}
```

State/key sao fixos por stack/ambiente. A role precisa consultar metadados de seguranca/versionamento do bucket e acessar apenas o state/lock aprovado. State ausente e recusado: bootstrap somente por dispatch explicito, uma stack por vez, e sem qualquer versao/delete marker historico. Nao recuperar recursos apagando state nem copiar backend de outra instalacao.

O helper recusa inputs secretos, overrides Terraform, checkout alterado, imports/moves/deletes/replacements. Valida o plano e aplica os mesmos bytes, com hashes e inputs novamente conferidos. Nao publica plano/state/configuracao; somente target/cloud-terraform-STACK-summary.json com contagens e proveniencia. --validate-only valida contrato offline; --apply e explicito e usa AWS real, portanto nao faz parte dos testes locais.

Auth exige release validado do mesmo run/SHA; package_cloud_function.py exporta somente artifact_jar, artifact_sha256 e source_commit, sem rebuild ou segredo. Estes campos nao podem ser injetados nas variables do JSON. Infra/Banco recebem outputs aprovados dos produtores: nenhum script le repositorios vizinhos ou HEAD remoto.

Antes da primeira entrega, preparar rede/cluster/banco/migrations/usuarios e segredos na ordem de dependencia. A entrega automatica de um repo nao coordena automaticamente mudancas dos outros; revisar contratos e ordem da promocao. Ativar a flag somente apos configurar os acessos e testar o ambiente. A existencia do workflow nao comprova CD executado.
