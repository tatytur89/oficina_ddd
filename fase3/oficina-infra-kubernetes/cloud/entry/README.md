# Entrada AWS preparada, ainda nao provisionada

Raiz independente de plataforma/addons, com backend S3 parcial por ambiente. Cria HTTP API, VPC Link, ALB **interno**, listener HTTPS e target group IP/8080. Nao cria EKS, VPC, banco, Lambda, certificados ou segredos. Nao altera o laboratorio local.

## Entradas e ordem

1. Plataforma fornece VPC, duas sub-redes privadas em AZs distintas e security group dos nodes/pods. Addons instalam AWS Load Balancer Controller com CRD TargetGroupBinding.
2. Banco/migrations/permissoes preparam `auth_clientes_v1`; Auth publica uma versao e alias `live`. Consumir `auth_function_name`, `auth_alias_name` e `auth_invoke_arn` qualificado de uma entrega aprovada.
3. Fornecer ACM certificado **ISSUED**, mesma conta/regiao, para `backend_server_name`. O certificado precisa ser confiavel para API Gateway. Terraform nao importa privada nem cria certificado. A verificacao do hostname ocorre por TLS/SNI; nao exige publicar ALB na internet.
4. Configurar backend privado, copiar `terraform.tfvars.example` para arquivo ignorado e revisar plano antes de qualquer apply. Exemplos usam IDs ficticios. Separar estados `oficina/dev/entry.tfstate` e `oficina/prod/entry.tfstate`; nao migrar/copiar state existente.
5. Implantar a API no namespace `oficina-dev` ou `oficina-prod`, com Service `oficina-api:8080`, imagem aprovada, banco migrado e configuracao do ambiente. Registrar seus IPs no target group usando o helper da API abaixo. Nao reaplicar automaticamente os manifests locais/issuer local no EKS.
6. Configurar API com `CLIENT_AUTH_ISSUER=urn:oficina:auth:homologacao` para dev ou `urn:oficina:auth:producao` para prod e `CLIENT_AUTH_JWKS_URI` igual ao output `jwks_uri`. Validar smoke real antes de anunciar URL ativa.

O ALB/TG/listener pertencem a este Terraform. O controller gerencia somente os targets via TargetGroupBinding, evitando dois donos ou ciclo com um Ingress que tambem criaria ALB. O security group informado deve ser efetivamente aplicado aos IPs dos Pods: baseline EKS/VPC CNI sem Security Groups for Pods; se usar SG por Pod, fornecer o grupo correto e revisar regras.

## Contratos HTTP e rede

Cada ambiente tem uma HTTP API distinta, com stage `$default` e URL sem prefixo dev/prod. Rotas exatas POST `/api/v1/auth/clientes/token` e GET `/.well-known/jwks.json` invocam somente o alias publicado. As duas permissoes Lambda restringem API, stage, metodo e caminho, conta e alias. Nao usa function URL nem permissao publica `*`.

Rotas de negocio, Swagger e acompanhamento seguem por VPC Link. `ANY /acompanhamento/{proxy+}` preserva os POSTs de aprovacao/recusa/avaliacao por chave. Nao ha rota `$default`, `/actuator` ou `/metrics`. JWT e autorizacao continuam na API, preservando o login ADMIN HS256 e cliente RS256. O limite do login e agregado por rota: 10 req/s, burst 20, melhor esforco. Limite geral: 100 req/s, burst 200; ajustar apos carga no ambiente real.

Gateway -> ALB usa HTTPS/443 com hostname verificado; ALB -> Pods usa HTTP/8080 privado. O grupo VPC Link nao possui ingress e so permite egress para ALB/443. ALB recebe somente desse grupo e so sai para grupo da API/8080. Nenhuma regra adicionada libera CIDRs publicos ou management 9090. O healthcheck usa GET `/api/v1/info`/200; ele testa resposta HTTP da aplicacao, nao substitui readiness nem prova disponibilidade SQL. API continua com suas probes.

Logs de acesso registram apenas ID de requisicao, status e latencias, sem URL/query/headers/identidade/corpos. Retencao 30 dias; ALB tem protecao de exclusao em prod. Observabilidade cloud completa, custom domain publico e entrega externa de alertas continuam separados desta etapa.

## Validacao local sem AWS

```powershell
terraform -chdir=cloud/entry fmt -check -recursive
terraform -chdir=cloud/entry init -backend=false -input=false
terraform -chdir=cloud/entry validate
terraform -chdir=cloud/entry test
```

Terraform 1.17.1 ou superior e necessario. Os 12 testes usam `mock_provider` e `command=plan`: nao chamam AWS nem criam recursos. Verificam rotas, TLS, rede, permissao e configuracoes invalidas. A validacao de VPC/AZ/grupos em plano real consulta metadados AWS; `map_public_ip_on_launch=false` nao prova sozinho o roteamento privado: usar os outputs privados da plataforma e conferir route tables no plano/homologacao.

Depois de um futuro apply aprovado, exportar outputs nao secretos de uma versao conhecida e renderizar **offline** na API:

```powershell
terraform -chdir=cloud/entry output -json > CAMINHO_PRIVADO/entry-outputs.json
# Na raiz do projeto oficina-api:
python scripts/render_cloud_binding.py --entry-outputs CAMINHO_PRIVADO/entry-outputs.json --environment dev --namespace oficina-dev > target/cloud-binding.json
```

O helper rejeita ambiente/namespace/ARN inconsistentes, mas nao atesta ownership real AWS. Ele nao aplica o manifesto. Aplicar o binding so no contexto EKS correto, depois do Service e dos CRDs; validar targets healthy. O overlay e CD/OIDC da API estao preparados no guia ATIVAR-CD-AWS da entrega integrada; bootstrap, applies e validacao reais continuam pendentes.

Referencias: [integracoes privadas HTTP API e remoção de prefixo de stage](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-private.html), [verificacao TLS](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-extensions-integration-tls-config.html), [TargetGroupBinding para ALB externo ao controller](https://kubernetes-sigs.github.io/aws-load-balancer-controller/latest/guide/targetgroupbinding/targetgroupbinding/).
