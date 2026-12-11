# CD local opt-in do banco

CI permanece independente. `deploy-local` exige `LOCAL_CD_ENABLED=true`, CI aprovado e push em `dev`/`main` ou workflow_dispatch nessas branches. Usa somente o runner `self-hosted, Windows, X64, oficina-fase3`. Pull requests nao implantam. Remotes, runner, configuracao privada e habilitacao do CD ainda precisam ser configurados manualmente.

Use um unico executor local para os quatro repositorios. Instale Python 3.12+, Terraform 1.17.1, PowerShell, Docker Linux e kubectl na conta do runner. Nao execute Terraform no checkout Actions. Preserve a raiz persistente ja aplicada `local/postgres` fora desse checkout. O wrapper sincroniza somente fontes TF/PS existentes no mesmo layout do checkout validado, com backup privado antes da copia; adicoes/remocoes exigem revisao manual. Nunca copia state/generated/tfvars/env. Falha antes de apply e execucao readonly restauram fontes anteriores; falha apos iniciar apply preserva fontes novas para investigar state parcial. Exige state existente e cluster novo previamente owned: `oficina-local-fase3`, contexto `kind-oficina-local-fase3`, API HTTPS loopback. Nunca adota o cluster legado `oficina-local`.

Antes de habilitar, faca backup privado e confirme state/backend ja privados fora do checkout; migracao manual so e necessaria quando isso ainda nao for verdadeiro, mantendo lineage e recursos. Pare outros processos Terraform e revise plano sem mudancas. Nao crie state vazio nem importe recursos. Crie TF_DATA_DIR privado. Config JSON, diretorios de state/dados e arquivos state devem ter ACL permitindo apenas conta runner/SYSTEM/Administrators; o script verifica isso. Nao publique esses arquivos em artifacts/Git. Essa migracao e preparacao de maquina ainda nao foram executadas nesta etapa.

Defina na maquina do runner `OFICINA_LOCAL_DATABASE_CONFIG` como caminho absoluto de JSON privado, contrato:

```json
{
  "schema_version": 1,
  "cluster_root": "C:/persistent/oficina-infra-kubernetes/local/cluster",
  "kubeconfig": "C:/persistent/oficina-infra-kubernetes/local/cluster/.generated/kubeconfig",
  "outputs_file": "C:/private/oficina-cd/database/database-outputs.json",
  "roots": {
    "database": {
      "root": "C:/persistent/oficina-infra-database/local/postgres",
      "state": "C:/private/oficina-cd/database/terraform.tfstate",
      "data_dir": "C:/private/oficina-cd/database/data"
    }
  }
}
```

Exemplos nao autorizam mover roots existentes. O state deve conter exatamente Service e StatefulSet PostgreSQL. CD fixa namespace `oficina-db-test-fase3`, `external_secrets=true` e referencia o Secret existente `postgres-secret`: a senha nao passa pelo Terraform nem e rotacionada pelo CD. A configuracao atual e PG16; upgrades de major exigem planejamento manual, nao push direto.

`python scripts/deploy_local_terraform.py` realiza somente plan revisado automaticamente; `--apply` e usado pelo job opt-in. Rejeita qualquer create/delete/replacement, drift ou recursos fora da allowlist, e nunca roda destroy. Saidas brutas de Terraform sao suprimidas para evitar vazamento. Apos apply, outputs JSON no caminho privado explicito incluem namespace/service_host/database_name/secret_name (sem senha), para consumo de Auth/API; nao sao artifacts GitHub.

Ordem operacional: plataforma primeiro, banco depois, Auth/API por seus workflows. Nao existe orquestracao automatica entre repositorios; push simultaneo nao garante essa ordem. Migrações de schema pertencem a API e o leitor restrito de Auth continua provisionado separadamente. Nenhum cloud deploy ou apply foi executado nesta implementacao do pipeline.

O wrapper exige TF_DATA_DIR existente, inicializado com backend local apontando para o state configurado. Nunca executa init -reconfigure, init -migrate-state nem altera caminho do backend: apenas init sem flags de migracao. Se a instalacao atual ja esta fora do checkout Actions e possui ACL privada, nenhuma migracao e necessaria.

Drift e bloqueado. A unica excecao e normalizacao vazia do provider Kubernetes no banco: null versus mapa/lista vazia em paths explicitamente permitidos de annotations/labels, args/command, node_selector, external_ips/load_balancer_source_ranges e limits do PVC. Valores concretos alterados continuam bloqueados; isso nao autoriza mudanca real no recurso.

