# API em Kubernetes cloud: renderizacao offline

`scripts/render_cloud_deployment.py --config <configuracao-publica.json>` escreve um `List` JSON com exatamente ConfigMap `api-cloud`, ServiceAccount, Deployment, Service e HPA `oficina-api`. Nao executa comandos, nao acessa AWS/Kubernetes e nao cria namespace, Secret, CA, ingress, migracoes ou bindings de target group. A renderizacao nao comprova deploy.

Configuracao aceita somente:

```json
{
  "environment": "dev",
  "aws_region": "sa-east-1",
  "aws_account_id": "123456789012",
  "image": "123456789012.dkr.ecr.sa-east-1.amazonaws.com/oficina-api@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "commit_sha": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "database": {
    "host": "oficina.cluster-abc.sa-east-1.rds.amazonaws.com",
    "name": "oficina_db",
    "ca_config_map": "rds-public-ca"
  },
  "jwks_uri": "https://testapi.execute-api.sa-east-1.amazonaws.com/.well-known/jwks.json"
}
```

Os valores acima sao marcadores, nao recursos implantados. Use os outputs aprovados da plataforma/banco/gateway do mesmo ambiente. A imagem exige digest ECR da conta/regiao informadas; `commit_sha` exige SHA Git completo. O renderizador valida formato e origem, mas nao consulta ECR nem inspeciona o JAR: a entrega deve verificar manifesto/checksums e a correspondencia real imagem/commit. O commit esperado fica em annotation; `APP_COMMIT_SHA` embutido na imagem nao e sobrescrito.

`dev` deriva namespace `oficina-dev` e issuer `urn:oficina:auth:homologacao`; `prod` deriva `oficina-prod` e `urn:oficina:auth:producao`. APIs Gateway separadas usam stage `$default`. Neste contrato o JWKS usa HTTPS no hostname execute-api da mesma regiao, sem prefixo de stage, query ou credenciais. Custom domains requerem evolucao explicita do contrato.

Antes do rollout, o namespace deve conter Secret **api-runtime** com somente as entradas necessarias: `SPRING_DATASOURCE_USERNAME`, `SPRING_DATASOURCE_PASSWORD`, `ADMIN_USER`, `ADMIN_PASSWORD`, `JWT_SECRET`. Os valores nunca entram nesta configuracao ou nos manifests. Sao referencias explicitas por chave; outras entradas do Secret nao podem substituir perfil/URL. O usuario runtime deve ter somente privilegios de negocio; a credencial **api-migration** pertence ao fluxo separado de migracoes e nao e montada na API.

O ConfigMap publico indicado em `database.ca_config_map` deve existir no mesmo namespace e conter `root.crt`, CA publica aprovada do RDS. Ela e montada somente para leitura. JDBC usa `sslmode=verify-full`, nome RDS da mesma regiao e perfil existente `aws`, com Hibernate `validate`. Ausencia de Secret/CA ou schema compativel impede inicializacao; nao ha fallback para o laboratorio.

Deployment inicia com duas replicas, usuario nao root, filesystem readonly, sem token de ServiceAccount e probes no listener privado de management 9090. Service ClusterIP oferece negocio 8080 e management 9090; somente 8080 deve integrar o ALB/TargetGroupBinding. HPA usa CPU 70%, minimo 2 e maximo 5. Isso configura o controlador, sem comprovar escalonamento real. SMTP e exportacao OTLP ficam desabilitados ate uma configuracao cloud aprovada. O renderer nao preserva sidecars, endpoints ou credenciais locais.

Ordem de entrega: validar artefato e configuracao; criar entradas privadas/CA por mecanismo externo; executar migracoes aprovadas com credencial separada; aguardar sucesso; aplicar manifests e TargetGroupBinding do gateway; verificar rollout, TLS/JWKS, autorizacao, health e carga. O fluxo de migracao/aplicacao pertence ao deploy, nao a este renderizador.

A entrega integrada usa `scripts/deploy_cloud_release.py` e o [guia AWS](../../../ATIVAR-CD-AWS.md). O config de entrega inclui identidade EKS/role/ECR/VPC/TG e valida nomes do projeto por ambiente; o exemplo fica em delivery-config.example.json. O renderizador isolado aceita somente seus sete campos documentados. Nenhum desses helpers configura Secrets ou namespaces.
