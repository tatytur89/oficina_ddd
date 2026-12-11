# Kubernetes local isolado da Fase 3

Os manifests novos sao YAML em sintaxe JSON (subconjunto de YAML), permitindo renderizacao e ajuste com Python padrao, sem dependencias de outro repositorio. Nao alteram o overlay legado `k8s/local`. Alvo exclusivo: cluster `oficina-local-fase3`, contexto `kind-oficina-local-fase3`, namespace compartilhado API/Auth `oficina-fase3`. A criacao/adocao do cluster nao pertence a este projeto.

## Contratos e ordem

1. Infra Kubernetes cria o cluster e os addons novos, incluindo Traefik com CRDs/provider e metrics-server. Infra Banco cria o PostgreSQL isolado e publica `service_host` e `database_name` por `terraform output -json` (aceita-se tambem um JSON simples com esses campos).
2. Esta aplicacao empacota suas migracoes e executa o helper em `--migrations-only`. O Job recebe credencial via Secret, aplica o pacote com checksum e precisa concluir antes do deploy da API.
3. A infraestrutura Banco configura o usuario leitor restrito a `auth_clientes_v1`, e o projeto Auth implanta `oficina-auth:8080`, suas chaves e o Secret proprio.
4. O helper completo reutiliza a migracao concluida e faz rollout da API, HPA e rotas do gateway.

```powershell
python scripts/package_migrations.py
python scripts/deploy_local_kubernetes.py --kubeconfig C:/CAMINHO/cluster/.generated/kubeconfig --context kind-oficina-local-fase3 --database-outputs C:/CAMINHO/database-outputs.json --api-env-file C:/CAMINHO/api.env --migration-package target/migrations --migrations-only
# Configurar o leitor e executar o deploy do Auth no projeto responsavel.
# Construir explicitamente a imagem local antes do deploy; o helper nao executa Maven nem Docker build.
python scripts/deploy_local_kubernetes.py --kubeconfig C:/CAMINHO/cluster/.generated/kubeconfig --context kind-oficina-local-fase3 --database-outputs C:/CAMINHO/database-outputs.json --api-env-file C:/CAMINHO/api.env --migration-package target/migrations --image oficina-api:fase3-local
```

O arquivo API explicito precisa de `SPRING_DATASOURCE_PASSWORD` (minimo 16), `JWT_SECRET` (minimo 32), `ADMIN_USER` e `ADMIN_PASSWORD` (minimo 12). `SPRING_DATASOURCE_USERNAME` e opcional, fixo em `oficina_user` neste laboratorio. Outros valores de um `.env` fornecido explicitamente sao ignorados, nunca copiados para o Secret. Nao publicar esse arquivo. Alterar Secret nao rotaciona senha de PostgreSQL/admin ja persistida. Nenhum script procura automaticamente repositorios vizinhos ou le configuracoes do ambiente legado.

`migration-job.json` e aplicado separadamente, nunca junto do rollout da API. ConfigMap `oficina-migrations-<hash>` e Job `oficina-schema-<hash>` identificam o pacote; um Job falho nao e apagado/recriado automaticamente e nenhum banco/PVC e removido. O pacote e verificado contra `manifest.json`. O helper nao gera/copia segredos em arquivos temporarios de manifests: o Secret e aplicado por stdin. Renderizados temporarios contem somente referencias de Secret e configuracao nao secreta.

## Rede, seguranca e observabilidade

Service API interno: `oficina-api:8080`; management: `oficina-api:9090`. JWT de cliente usa emissor local e `http://oficina-auth:8080/.well-known/jwks.json`. API roda como UID/GID 1001, filesystem somente leitura, sem token de ServiceAccount; `/tmp` e logs usam volumes efemeros. SMTP permanece desabilitado. `ddl-auto=validate` exige o schema aplicado.

Ingress host `oficina-fase3.local`, HTTP loopback 8091 reservado pelo cluster. API/documentacao/acompanhamento vao para `oficina-api`; token CPF e JWKS vao para `oficina-auth`, com prioridade superior. O endpoint de token aplica primeiro um header constante sobrescrito pelo gateway e depois RateLimit agregado de alvo 10/s e burst 20. O cliente nao escolhe seu bucket; o controle e melhor esforco e local ao unico controlador Traefik do laboratorio. JWKS nao compartilha esse limite. Health e Prometheus nao sao publicados pelo Ingress.

HPA mantem 2 a 5 replicas por CPU alvo 70%. A configuracao nao fixa `spec.replicas` para nao disputar com o HPA. Coleta externa de observabilidade nao e presumida: `--otlp-endpoint` e uma opcao explicita para um coletor alcancavel dentro do novo cluster; quando omitida o exportador continua desabilitado. ECS permanece no stdout/arquivo e Prometheus somente na porta management; os logs do Pod sao efemeros e nao substituem uma instalacao de Loki/coletor Kubernetes.

Relatorio sem credenciais: `target/kubernetes-local-deploy.json`. Confirmar rollout, commit da imagem, migracao, autenticacao e HPA com verificacoes reais antes de declarar a etapa validada. Esta configuracao local nao comprova Lambda, RDS ou deploy em nuvem.

## Verificacao executada

O laboratorio isolado foi implantado: dois nodes Ready, PostgreSQL 16.16 com PVC proprio, migracoes V001 a V004 concluidas pelo Job, Auth pronto e duas replicas API disponiveis. HPA 2..5 com alvo CPU 70% possui metricas ativas; CPU/memoria foram consultadas pela Metrics API. Essa verificacao confirma configuracao e coleta, sem alegar um ensaio de scale-out sob carga.

Foram aprovadas 33 verificacoes HTTP pelo gateway, incluindo CPF/JWT, abertura de OS, propriedade de recursos, bloqueio de operacoes administrativas e inativacao imediata. O burst de 80 pedidos com headers de bucket/IP forjados resultou em 21 respostas 400 e 59 respostas 429. O leitor possui SELECT na view e nao possui SELECT em clientes/usuarios nem INSERT em clientes. Health/Prometheus nao sao expostos pelo gateway. Os nos Docker legados conservaram identidade, estado e portas.

O verificador recebe o artefato e as imagens esperadas explicitamente:

```powershell
$env:OFICINA_TEST_CPF = 'CPF_SINTETICO_ATIVO'
python scripts/check_kubernetes_local.py --kubeconfig CAMINHO --context kind-oficina-local-fase3 --api-image oficina-api:fase3-local --auth-image oficina-auth:fase3-local --migration-job oficina-schema-HASH --migration-manifest target/migrations/manifest.json
```

O hash/nome do Job vem de `target/kubernetes-local-deploy.json`. Usar o CPF de uma fixture ativa cadastrada no laboratorio; o verificador nao cria clientes nem imprime o token. Ele verifica o owner do cluster, integridade do pacote, workloads, HPA/metricas, gateway/autorizacao, probes privados e preservacao dos nodes legados. A leitura de subprocessos usa UTF-8 explicitamente para preservar checksums de conteudo com acentos no Windows.

Evidencias locais regeneraveis: `target/etapa8-kubernetes-check.log`, `target/etapa8-gateway-smoke.json` e `target/etapa8-rate-limit.json`. SMTP continua desabilitado; credenciais e chaves privadas ficam fora dos arquivos versionados.
