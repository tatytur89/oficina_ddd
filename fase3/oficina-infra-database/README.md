# Oficina - infraestrutura de banco

Leitor no novo cluster local: depois de aplicar as migracoes pela API, executar `python scripts/configure_kubernetes_auth_reader.py --kubeconfig CAMINHO --context kind-oficina-local-fase3 --output .generated/kubernetes-reader.env`. O helper valida endpoint/nodes/pod PostgreSQL 16, recusa papel ou arquivo existentes e concede somente leitura da view de autenticacao. O arquivo gerado e privado; forneca seu caminho explicitamente ao deploy do projeto Auth. O helper nao aplica schema nem reutiliza credenciais do Compose.

Projeto independente preparado na etapa 2. Provisiona armazenamento PostgreSQL local ou RDS PostgreSQL gerenciado. Nao possui codigo da aplicacao, consulta CPF, tabelas de negocio nem Job de migracao. CI faz fmt/init sem backend/validate; CD nuvem e bootstrap de usuarios SQL em nuvem ainda estao pendentes. O [leitor de autenticacao local](docs/leitor-auth-local.md) pode ser criado explicitamente no PostgreSQL 16 do Compose novo, apos as migracoes da API.

## Tecnologias e responsabilidade

Terraform, Kubernetes provider, PostgreSQL 16 (baseline de novos ambientes), AWS RDS, VPC Security Groups e Secrets Manager. A VPC/sub-redes sao do projeto Kubernetes; este projeto recebe IDs explicitos e concede acesso aos grupos tecnicos declarados. [Diagrama especifico](diagramas/arquitetura.mmd). Swagger/Postman nao se aplica a infraestrutura; a API e documentada no projeto oficina-api.

`local/postgres` contem StatefulSet, Service, Secret opcional e PVC com Retain; nao cria namespace nem executa migracoes. `cloud/database` contem RDS privado, DB subnet group, SG, backup e protecao contra exclusao. Usuario administrador gerenciado pelo RDS nao deve ser usado pela Function; bootstrap de usuarios tecnicos e estagio de GRANT SELECT no RDS virao em etapa posterior. O leitor do Compose local usa o procedimento explicito descrito acima.

## Validar sem criar recursos

```powershell
terraform fmt -check -recursive
terraform -chdir=local/postgres init -backend=false -input=false
terraform -chdir=local/postgres validate
terraform -chdir=cloud/database init -backend=false -input=false
terraform -chdir=cloud/database validate
```

## Banco local novo e isolado (provisionamento posterior)

Escolher explicitamente o kubeconfig gerado pelo projeto Kubernetes e um contexto local. Defaults: `kind-oficina-local-fase3` e namespace `oficina-db-test-fase3`, separado de `oficina-local`. A aplicacao/orquestrador cria esse namespace antes do plan. Nao importar/copiar volumes PG18.4 existentes: a imagem de novos volumes e PG16 e nao faz downgrade. `postgres_image` permite fixar um digest validado em etapa posterior; o default `postgres:16` acompanha a baseline major.

```powershell
$clusterConfig = 'C:/CAMINHO/EXPLICITO/oficina-infra-kubernetes/local/cluster/.generated/kubeconfig'
$clusterContext = 'kind-oficina-local-fase3'
# Criar namespace somente num laboratorio novo cuja propriedade foi conferida:
kubectl --kubeconfig $clusterConfig --context $clusterContext create namespace oficina-db-test-fase3
# Prefira TF_VAR_database_password no processo; nao guardar a senha no comando ou Git.
# Alternativa: external_secrets=true exige postgres-secret criado pelo orquestrador.
terraform -chdir=local/postgres init -input=false
terraform -chdir=local/postgres plan "-var=kubeconfig_path=$clusterConfig" "-var=context=$clusterContext" -out=database.tfplan
# Revisar antes de terraform -chdir=local/postgres apply database.tfplan
```

Senha exige 16 caracteres. Com `external_secrets=false` o state contem o valor do Secret: estado/plano devem ser privados. `external_secrets=true` referencia um Secret externo sem ler seu valor para state, mas requer que ele exista. O Secret tem POSTGRES_DB=oficina_db, POSTGRES_USER=oficina_user e POSTGRES_PASSWORD. Alterar Secret nao rotaciona senha de banco ja inicializado.

Outputs `namespace`, `service_host`, `service_name`, `secret_name` e `database_name` sao o contrato para o Job de migracao de oficina-api. Ordem: namespace -> Secret/banco -> pacote de migracoes versionado aplicado pela API -> API com ddl-auto=validate. Nao ha paths `../oficina-api/src` nem leitura de codigo alheio. Estas raizes Terraform nao instalam o usuario/select da Function; o script do leitor Compose e uma operacao local separada e explicita.

## RDS novo em nuvem (nao provisionado nesta etapa)

Copiar cloud/database/terraform.tfvars.example e preencher VPC/sub-redes/grupos recebidos da plataforma. Grupos de aplicacao e autenticacao sao criados antes pela plataforma, evitando ciclo Lambda/RDS. O projeto nao cria VPC, EKS, Lambda ou outro grupo para a Function.

Cloud usa backend S3 parcial: bucket/key/region/encryption/locking devem ser configurados fora do codigo; separar chaves `oficina/dev/database.tfstate` e `oficina/prod/database.tfstate`. Usar identidade federada no CD futuro. `environment` exige dev/prod; nomes incluem ambiente. As raizes novas nao adotam recursos do Terraform legado; inventario e migracao/importacao controlada do state sao uma tarefa separada. Nao executar destroy/recreate de RDS para separar projetos.

A senha mestra e gerenciada pelo RDS/Secrets Manager; outputs publicam somente sua referencia ARN, nunca valor. Antes de deploy, confirmar a versao oferecida pelo provedor. Documentacao de schema/ER pertence a API. Bootstrap futuro: usuario tecnico sem SELECT -> migracao cria auth_clientes_v1 -> pipeline Banco concede SELECT somente na interface -> habilita Function.

Destroy local preserva PVC mas destruir namespace/cluster perde os dados; backup continua necessario. RDS tem protecao contra exclusao e snapshot final por padrao; recursos e snapshots podem gerar custo. Nenhum link de deploy ativo e anunciado sem evidencia.

CI/CD local opt-in: [configuracao e limites](docs/cd-local.md).

## CD Terraform cloud preparado

[Contrato de ativacao](docs/cloud-terraform-cd.md): workflow independente, OIDC por stack/ambiente, backend S3 protegido e apply do plano salvo com bloqueio de exclusoes/substituicoes. Auth usa apenas seu release testado do mesmo SHA. Acesso, roles, estado inicial e execucao reais continuam pendentes.
