# Auth Lambda AWS - root independente

Este root prepara a Function Java 21, role de execucao, log group, versoes imutaveis e alias `live`. Nao houve apply AWS. Reutiliza subnets privadas e `authentication_security_group_id` existentes da plataforma; nao cria VPC, SG, banco, gateway ou valor de segredo. `dev` usa issuer `urn:oficina:auth:homologacao`; `prod` usa `urn:oficina:auth:producao`.

## Ordem e contratos

1. Plataforma entrega subnets privadas e SG Auth. Banco aceita esse SG em 5432 e possui usuario leitor limitado a `auth_clientes_v1`, depois das migrations da API. Este root nao concede privilegios SQL nem altera SGs de terceiros.
2. Operador cria e preenche um Secrets Manager existente fora do Terraform/Git. O segredo AWSCURRENT deve conter JSON com valores textuais: `AUTH_PRIVATE_KEY_PEM` (PKCS8), `AUTH_PUBLIC_KEY_PEM` (X509), `AUTH_KID`, `AUTH_ISSUER`, `JDBC_DATABASE_URL`, `DB_USERNAME`, `DB_PASSWORD`. Campo opcional `AUTH_ADDITIONAL_JWKS_JSON` e uma STRING contendo o objeto publico de rotacao `{"keys":[...]}`. Nao colocar este documento, chaves ou senha em tfvars/state/env/versionamento.
3. Endpoint JDBC exige TLS `sslmode=verify-full` e `sslrootcert` apontando para CA publica confiavel (`/opt/rds/global-bundle.pem`, por exemplo). O pgJDBC 42.7.12 le sslrootcert como arquivo: o valor `system` nao e suportado e e recusado. Somente os nomes exatos minusculos sslmode e sslrootcert sao aceitos, sem encoding dos nomes e sem duplicatas; overrides de factory/verificador SSL sao recusados. Disponibilizar CA publica por layer previamente aprovada quando necessario, via `layer_arns`. Sem CA confiavel a conexao deve falhar; nao usar disable ou NonValidatingFactory.
4. As subnets precisam de rota privada funcional ao banco e Secrets Manager: VPC endpoint com DNS/SG/policy corretos ou NAT previamente aprovado. Lambda em subnet privada nao ganha acesso a Secrets Manager automaticamente. O SG e os endpoints pertencem a plataforma; revisar egress existente antes do apply.
5. Entregar o JAR previamente testado e os hashes reais, inicializar backend S3 privado e revisar plano. Depois o gateway consome outputs abaixo e cria permissions somente para duas rotas/alias.

Backend S3 e parcial e separado dos roots de plataforma/banco/entrada. Configurar bucket/key por ambiente, criptografia, locking e credenciais fora dos fontes. Nunca copiar state ou executar destroy/import para adaptar um ambiente existente sem inventario.

```powershell
# Validacao estatica: nao consulta conta AWS e nao provisiona recursos.
terraform init -backend=false
terraform validate
terraform test
# Deploy futuro exige inputs reais, backend privado e revisao do plano.
```

Os tests usam provider MOCK e um arquivo textual exclusivamente como fixture de hash: ele nao e um JAR implantavel. O plano real usa `artifact_jar` do pacote validado e verifica SHA256 dos bytes contra `artifact_sha256`. `source_commit` deve corresponder ao Git SHA completo do build testado; este root nao substitui a verificacao de proveniencia do pipeline.

Outputs gateway: `auth_function_name`, `auth_function_arn`, `auth_function_version`, `auth_alias_name`, `auth_alias_arn`, `auth_invoke_arn` (QUALIFICADO pelo alias). Gateway deve criar `aws_lambda_permission` com qualifier do alias, principal apigateway e source ARN limitado a POST `/api/v1/auth/clientes/token` e GET `/.well-known/jwks.json` na mesma regiao/conta. APIs isoladas por ambiente podem usar stage `$default` para preservar rawPath do contrato.

## Runtime e limites

Handler: `br.com.fiap.auth.adapters.lambda.LambdaHandler::handleRequest`, payload HTTP API v2. Apenas ARN do segredo e issuer esperado ficam no environment. O SDK AWS v2 busca AWSCURRENT com timeout total de cinco segundos; carregamento JSON limitado a 64 KiB, cache por execution environment de no maximo 300 segundos e retry limitado a dez segundos em falha. Segredo vencido nao possui fallback stale. Chaves e senha permanecem em memoria, sem arquivos temporarios; excecoes externas sao genericas e nao incluem causa, JSON ou resposta AWS.

JWT continua RS256/TTL900, JWKS publico, CPF e status conforme contrato existente. Rotacao exige publicar as chaves publicas antes, aguardar caches e manter antigas durante validade dos tokens; cache de segredo nao significa rotacao automatica. HTTP local e modo de arquivos/env existentes continuam separados. Lambda nao inicia servidores privados 8080/9091. A instrumentacao HTTP local nao e prova de logs/traces cloud: CloudWatch/OTLP, smoke real, IAM e rede devem ser validados na AWS.

IAM concede GetSecretValue somente ao ARN informado, opcional kms:Decrypt restrito a CMK/Secrets Manager/encryption context, e escrita somente no log group da Function. Operacoes ENI exigidas pelo servico Lambda usam Resource `*`; explicit deny com `lambda:SourceFunctionArn` impede o codigo da propria Function de criar/alterar ENIs. Nao ha acesso a S3, outros segredos ou KMS wildcard. Ler e descrever ENIs continua limitado pelo modelo de autorizacao EC2, nao por um SG criado neste root.

Referencias oficiais: [handler Java](https://docs.aws.amazon.com/lambda/latest/dg/java-handler.html), [Secrets Manager SDK v2](https://docs.aws.amazon.com/sdk-for-java/latest/developer-guide/java_secrets-manager_code_examples.html), [SDK 2.60.4](https://github.com/aws/aws-sdk-java-v2/releases/tag/2.60.4), [Terraform Lambda](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/lambda_function).

Validacao desta preparacao: Terraform 1.17.1, validate/fmt e oito cenarios com provider mock e command=plan aprovados; Maven verify com 69 testes aprovados. Os testes nao comprovam conectividade, CA instalada, cold start ou politicas aplicadas no servico AWS.
