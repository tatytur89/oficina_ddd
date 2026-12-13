# Oficina - infraestrutura Kubernetes

Projeto independente preparado na etapa 2. CI valida Terraform sem credenciais de nuvem, sem plan e sem apply. O CD automatico de homologacao/producao ainda sera implementado; este projeto nao comprova deploy em nuvem.

## Responsabilidade

Terraform da VPC/sub-redes, EKS, identidade de rede da Function, IAM do AWS Load Balancer Controller e addons de entrada/metricas. A VPC tem um unico dono: este projeto. Banco e Function recebem outputs explicitos; nao leem caminhos de outro repositorio. HPA/manifests da aplicacao pertencem a oficina-api. Gateway HTTP/VPC Link/ALB interno possuem fontes em cloud/entry, ainda nao provisionados; observabilidade em nuvem e trabalho posterior; gateway e observabilidade Kubernetes locais ja foram aplicados, com estado de entrada separado da plataforma para evitar ciclos.

- Local: kind 0.33.0, Kubernetes 1.34.11, Terraform >=1.5, Docker Linux, Windows PowerShell 5.1+, kubectl, Helm provider.
- Nuvem: AWS provider, EKS/VPC, Helm, AWS CLI e identidade federada nas futuras pipelines.
- [Diagrama especifico](diagramas/arquitetura.mmd).
- [Gateway local da etapa 5](local/gateway/README.md): roteamento API/Function em loopback e limite de trafego do login, usando rede Docker externa explicita. Nao representa deploy em nuvem.
- [Observabilidade local da etapa 7](local/observability/README.md): Prometheus/Grafana/Tempo/Loki/OTel Collector, com painel e alertas versionados, JSON em volume readonly e traces OTLP. A stack Compose mede processo/JVM; a extensao Kubernetes tambem coleta recursos dos dois kubelets com TLS e metricas/logs/traces dos componentes. Validacao cloud permanece pendente.
- Swagger/Postman: nao possui API de negocio; consumir o link publicado por oficina-api apos seu deploy.

## Validar sem provisionar

```powershell
terraform fmt -check -recursive
terraform -chdir=local/cluster init -backend=false -input=false
terraform -chdir=local/cluster validate
terraform -chdir=local/addons init -backend=false -input=false
terraform -chdir=local/addons validate
terraform -chdir=cloud/platform init -backend=false -input=false
terraform -chdir=cloud/platform validate
terraform -chdir=cloud/addons init -backend=false -input=false
terraform -chdir=cloud/addons validate
```

## Laboratorio isolado

A etapa 8 foi executada no cluster novo `oficina-local-fase3`: dois nodes Ready, Traefik com CRDs e metrics-server disponivel. PostgreSQL, migracoes, Auth e API foram integrados pelos respectivos projetos, sem adotar o cluster legado. A Metrics API disponibiliza CPU e memoria; o HPA da API usa CPU como alvo (70%), entre duas e cinco replicas. O deploy integrado e documentado em `oficina-api/k8s/fase3/README.md`; outputs e kubeconfig sao passados explicitamente, sem dependencia de caminhos entre repositorios. Nenhum recurso de nuvem foi provisionado.

Defaults novos: cluster `oficina-local-fase3`, HTTP loopback 8091 e HTTPS 8444. As portas devem estar livres. Nao reutilizar o nome, kubeconfig ou volumes de `oficina-local`. Os helpers preservam a verificacao original de ownership (root absoluto, Engine ID, IDs dos containers e mutex); um cluster existente nao e adotado. Criar um novo cluster e uma operacao separada da validacao estatica.

```powershell
terraform -chdir=local/cluster init -input=false
terraform -chdir=local/cluster plan -out=cluster.tfplan
# Revisar o plano antes de terraform -chdir=local/cluster apply cluster.tfplan
$clusterConfig = [IO.Path]::GetFullPath('local/cluster/.generated/kubeconfig')
$clusterContext = 'kind-oficina-local-fase3'
# Depois do cluster criado, instalar addons em raiz e state independentes:
terraform -chdir=local/addons init -input=false
terraform -chdir=local/addons plan "-var=kubeconfig_path=$clusterConfig" "-var=context=$clusterContext" -out=addons.tfplan
# Revisar antes de terraform -chdir=local/addons apply addons.tfplan
kubectl --kubeconfig $clusterConfig --context $clusterContext get nodes
```

O namespace de negocio e criado pelo fluxo da aplicacao; os addons criam somente seus namespaces tecnicos. O seletor dos providers Traefik e `app.kubernetes.io/part-of=oficina-fase3`, correspondente aos Ingress/Middlewares do novo overlay. Vault nao e requisito deste laboratorio. Excluir o cluster elimina seus volumes; nao executar destroy para reorganizar diretorios.

## Nuvem e contratos de outputs

`cloud/platform` publica VPC, sub-redes privadas/do banco, security groups de aplicacao/autenticacao, cluster, regiao e role do controller. `cloud/addons` consome os valores; nao cria outra VPC. Passar output de uma versao aprovada por arquivo de configuracao protegido/artefato nao secreto. Nunca consumir automaticamente HEAD de outro repositorio.

Cloud usa backend S3 parcial: configure bucket/key/region/encryption/locking antes de qualquer init de deploy. Chaves distintas por raiz e ambiente, por exemplo `oficina/dev/platform.tfstate`, `oficina/dev/addons.tfstate` e equivalentes prod. `dev` e homologacao; `prod` e producao. Copiar os exemplos de variaveis e substituir todos os marcadores; CIDR publico restrito e obrigatorio. Nomes de recursos incluem ambiente; isto representa novos ambientes, nao uma migracao automatica dos recursos antigos.

Nao aplicar as novas raizes sobre recursos existentes sem inventario, backup e plano de importacao/movimentacao de state. Nao copiar terraform.tfstate ou .generated de outra raiz. O Terraform legado original permanece intacto.

Pendencias: provisionar/validar a entrada preparada em cloud/entry, observabilidade cloud, backend remoto real/OIDC e CD automatico, validacao da versao EKS oferecida pela regiao antes do provisionamento. Links de deploy so serao registrados com recursos realmente ativos.

CI/CD local opt-in: [configuracao e limites](docs/cd-local.md).

## Validacao dos alertas locais

[Procedimento, evidencias e limites](local/observability/kubernetes/ALERTS.md): cinco regras originais, sete cenarios/23 assercoes promtool e 89 testes offline aprovados. Entrega interna via Alertmanager/webhook; nenhum canal externo configurado. Quatro testes Java de emissao adicionais aprovados, sem envio de e-mail. O canario usa metricas sinteticas em Prometheus separado e preserva a janela de cinco minutos.

## Entrada cloud preparada

[cloud/entry](cloud/entry/README.md): HTTP API por ambiente, alias Auth qualificado, VPC Link e ALB interno HTTPS, target group IP para API. Contratos validados com AWS simulada, sem apply. O helper offline da API renderiza TargetGroupBinding a partir dos outputs explicitos; overlay cloud completo e CD/OIDC continuam pendentes.

## Identidade de entrega AWS preparada

[cloud/delivery](cloud/delivery/README.md) define ECR imutavel, role GitHub OIDC com subject exato e acesso EKS a um namespace por ambiente. O [workflow AWS da API](../ATIVAR-CD-AWS.md) e opt-in e nao aplica Terraform. Oito planos mock aprovados; bootstrap/provisionamento e teste real continuam pendentes.

## CD Terraform cloud preparado

[Contrato de ativacao](docs/cloud-terraform-cd.md): workflow independente, OIDC por stack/ambiente, backend S3 protegido e apply do plano salvo com bloqueio de exclusoes/substituicoes. Auth usa apenas seu release testado do mesmo SHA. Acesso, roles, estado inicial e execucao reais continuam pendentes.
