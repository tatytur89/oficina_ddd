# CD local opt-in

CI continua independente em cada repositorio. O job `deploy-local` fica desativado ate definir a variavel de repositorio `LOCAL_CD_ENABLED=true`. Executa somente apos CI aprovado em push para `dev`/`main` ou workflow_dispatch dessas branches; pull requests nunca implantam.

Cadastre um unico runner da maquina de laboratorio com labels `self-hosted`, `Windows`, `X64`, `oficina-fase3`. Ele precisa de Python 3.12+, Terraform 1.17.1, PowerShell, Docker Linux, kind 0.33.0 e kubectl no PATH da conta do servico. O Docker deve estar disponivel para essa mesma conta. Remotes, cadastro do runner e variavel opt-in ainda sao configuracao manual; nenhum workflow foi executado no GitHub nesta etapa.

O runner executa codigo do repositorio: limite permissao de push nas branches e use somente repositorios/contribuidores confiaveis. Mantenha somente um runner local executor para serializar os quatro repositorios; concurrency de workflow so coordena execucoes dentro de um repositorio.

## Persistencia obrigatoria

Nao execute Terraform no checkout temporario de Actions. Preserve as raizes locais ja aplicadas em seu caminho absoluto original: `local/cluster` e `local/addons`. O owner do kind e o input do terraform_data registram esse caminho. **Nao mova essas raizes nem altere seus scripts de lifecycle automaticamente.** O job sincroniza somente arquivos `.tf` e `.ps1` ja existentes no mesmo layout, tolerando CRLF/LF. Antes de copiar, arquiva backup das fontes na pasta privada do state. Adicoes/remocoes de fontes e mudancas em scripts lifecycle do cluster exigem revisao manual. Falha de init/validate/plan restaura as fontes anteriores; execucao sem --apply tambem restaura. Depois de iniciar apply, preserva a fonte nova mesmo se houver falha parcial. State, generated, tfvars, env e backend settings nao sao copiados.

Antes de habilitar CD, pare outros processos Terraform, faca backup privado dos states e confirme que o backend local existente aponta para um state privado fora do checkout; somente se necessario, migre manualmente para outro arquivo (`terraform init -migrate-state -backend-config=path=...`, na raiz persistente atual). Confirme lineage, recursos e plano sem mudancas. Nao crie state vazio, nao importe/adote recursos e nao copie um state antigo sobre um mais novo. Essa preparacao nao foi automatizada para evitar perda de ownership/state. O laboratorio atual continua usando seu state existente ate essa preparacao ser feita.

Crie pastas privadas para state e TF_DATA_DIR; ACL deve permitir apenas a conta do runner, SYSTEM e Administrators. A mesma regra vale para o JSON de configuracao. O wrapper verifica ACL desses caminhos e recusa acesso concedido a outros principals. States, planos, configs e outputs nunca entram em artifacts ou Git. O kubeconfig privado continua em `local/cluster/.generated/kubeconfig` na raiz persistente.

Configure **no ambiente da maquina/conta do runner**, nao como entrada do workflow, `OFICINA_LOCAL_PLATFORM_CONFIG` apontando para um JSON privado absoluto com este contrato (substitua todos os exemplos):

```json
{
  "schema_version": 1,
  "cluster_root": "C:/persistent/oficina-infra-kubernetes/local/cluster",
  "kubeconfig": "C:/persistent/oficina-infra-kubernetes/local/cluster/.generated/kubeconfig",
  "roots": {
    "cluster": {
      "root": "C:/persistent/oficina-infra-kubernetes/local/cluster",
      "state": "C:/private/oficina-cd/platform/cluster/terraform.tfstate",
      "data_dir": "C:/private/oficina-cd/platform/cluster/data"
    },
    "addons": {
      "root": "C:/persistent/oficina-infra-kubernetes/local/addons",
      "state": "C:/private/oficina-cd/platform/addons/terraform.tfstate",
      "data_dir": "C:/private/oficina-cd/platform/addons/data"
    }
  }
}
```

Os caminhos sao exemplos, nao instrucoes para mover a instalacao existente. O cluster deve estar previamente criado e Ready, com owner/EngineID/IDs dos dois containers correspondentes. O wrapper nao cria/adota cluster ausente. So aceita contexto `kind-oficina-local-fase3`, API Kubernetes HTTPS em 127.0.0.1, portas 8091/8444, state existente com os recursos exatos e plano sem drift, create/delete/replacement. Updates locais permitidos sao aplicados a partir do mesmo plano verificado. Terraform/Helm nunca tem saida bruta publicada, pois podem ecoar valores sensiveis.

Validacao sem apply: `python scripts/deploy_local_terraform.py`. Implantacao opt-in: o workflow chama `python scripts/deploy_local_terraform.py --apply`. Ordem interna: cluster existente, depois addons. O script nao modifica manifests cloud nem executa destroy.

## Ordem entre repositorios

Execute plataforma, depois banco, depois Auth/API conforme os contratos de seus repositorios. Nao ha encadeamento automatico entre quatro repositorios ainda: um push simultaneo nao estabelece dependencias. Banco verifica cluster existente e publica outputs privados versionados por `schema_version=1` na configuracao; Auth/API devem receber o caminho explicito desse arquivo. A infraestrutura nao migra schema nem reescreve credenciais da aplicacao.

O wrapper exige TF_DATA_DIR existente, inicializado com backend local apontando para o state configurado. Nunca executa init -reconfigure, init -migrate-state nem altera caminho do backend: apenas init sem flags de migracao. Se a instalacao atual ja esta fora do checkout Actions e possui ACL privada, nenhuma migracao e necessaria.

Drift e bloqueado. A unica excecao e normalizacao vazia do provider Kubernetes no banco: null versus mapa/lista vazia em paths explicitamente permitidos de annotations/labels, args/command, node_selector, external_ips/load_balancer_source_ranges e limits do PVC. Valores concretos alterados continuam bloqueados; isso nao autoriza mudanca real no recurso.

