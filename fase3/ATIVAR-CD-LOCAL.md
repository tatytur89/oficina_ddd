# Ativar o CD Kubernetes local

Este guia e destinado ao proprietario ou administrador de `tatytur89/oficina_ddd`. O CI da Fase 3 ja pode validar os quatro componentes; isso nao significa que o CD local esteja habilitado. A conta utilizada nesta entrega tem permissao de push, mas nao de administracao/manutencao. Cadastro do runner e ativacao dependem do owner; essas operacoes nao foram realizadas. Deixe `LOCAL_CD_ENABLED` ausente ou `false` ate concluir os passos abaixo.

## 1. Proteger o acesso ao computador

O repositorio e publico. Um runner self-hosted executa codigo com os acessos da conta Windows e nao deve executar pull requests ou codigo nao revisado. Antes de habilitar CD, proteja a branch `isac`, unica autorizada pelo workflow raiz a implantar: revisao obrigatoria, checks aprovados e restricao de push. Revise especialmente alteracoes de workflows e scripts. A flag de CD nao substitui essas regras e nao torna seguro um workflow malicioso.

Em **Settings > Actions > Runners**, o owner deve cadastrar um unico runner confiavel, dedicado ao laboratorio, com labels `self-hosted`, `Windows`, `X64`, `oficina-fase3`. Use a instrucao de registro exibida pelo proprio GitHub. Nao publique tokens de registro, credenciais Git ou configuracao privada em issues, logs ou arquivos do projeto.

Instale as ferramentas exigidas pelos scripts: Python 3.12, Java 21, Terraform 1.17.1, Docker Desktop em modo Linux containers, kind 0.33.0 e kubectl. O runner precisa suportar as versoes dos actions utilizadas. A conta que executa seu servico deve ser a mesma proprietaria do Docker local, do cluster e dos arquivos privados. Reinicie o servico apos ajustar o ambiente.

## 2. Preservar o laboratorio existente

Use exclusivamente `oficina-local-fase3`, contexto `kind-oficina-local-fase3`. Nao reutilize `oficina-local`. API/Auth pertencem ao namespace `oficina-fase3`; PostgreSQL, a `oficina-db-test-fase3`.

As raizes Terraform persistentes devem continuar em seus caminhos absolutos originais, fora do checkout descartavel do Actions. State existente, lineage, owner marker, Engine ID, IDs dos dois nodes e kubeconfig precisam corresponder ao laboratorio. Nao mova essas raizes, nao crie state vazio e nao adote recursos existentes. Os scripts de CD nao criam/recriam cluster, nao executam destroy e nao migram/reconfiguram backend automaticamente.

Se o state e TF_DATA_DIR atuais ja estao fora do checkout e possuem ACL privada, nao ha necessidade de migrar backend. Caso contrario, a preparacao deve ser manual, com backup privado e verificacao do plano antes de habilitar o runner. JSON de configuracao, state, plano, kubeconfig, envs e chaves devem permitir acesso somente a conta do runner, SYSTEM e Administrators. Nunca os copie para artifacts ou Git.

## 3. Definir quatro configuracoes privadas

Na conta/processo do runner, configure as quatro variaveis de ambiente abaixo. Cada valor e um **caminho absoluto de JSON privado**, nao o conteudo do JSON. Os caminhos sao exemplos; nao apontam para arquivos desta entrega.

| Variavel de maquina | Exemplo de valor | Contrato |
| --- | --- | --- |
| `OFICINA_LOCAL_PLATFORM_CONFIG` | `C:/PRIVADO/CD/platform.json` | [Plataforma](oficina-infra-kubernetes/docs/cd-local.md) |
| `OFICINA_LOCAL_DATABASE_CONFIG` | `C:/PRIVADO/CD/database.json` | [Banco](oficina-infra-database/docs/cd-local.md) |
| `OFICINA_LOCAL_AUTH_CONFIG` | `C:/PRIVADO/CD/auth.json` | [Auth](oficina-auth/docs/ci-cd-local.md) |
| `OFICINA_LOCAL_API_CONFIG` | `C:/PRIVADO/CD/api.json` | [API](oficina-api/docs/cd-local.md) |

Plataforma/banco usam `schema_version=1`, roots e states privados explicitos, TF_DATA_DIR ja inicializado e kubeconfig do cluster owned. O banco utiliza `external_secrets=true` e Secret existente; sua senha nao passa pelo Terraform. Seu arquivo privado de outputs deve ser o mesmo informado explicitamente a API. Auth recebe o env do usuario leitor restrito e a pasta de chaves RSA. API recebe seu env privado e os outputs do banco. Credenciais e chaves nao fazem parte do pacote de release.

## 4. Conferir a ordem de entrega

Na primeira preparacao, a ordem e: plataforma existente (cluster, depois addons), banco, migracoes da API, leitor restrito e Auth, por fim API. Migracoes pertencem a API; o deploy da API tambem verifica/aplica seu pacote antes do rollout. A infraestrutura nao aplica schema nem gera automaticamente as chaves do Auth.

O monorepositorio mantem os componentes sob `fase3/`. O workflow raiz [Fase 3 CI e CD local](../.github/workflows/fase3-ci.yml) executa a matriz de validacao dos quatro componentes e, depois de todos aprovados, o job `deploy-local`. Esse job exige flag verdadeira e push ou workflow_dispatch na branch `isac`; PRs nunca o executam. Os quatro workflows aninhados sao preservados para futura separacao em repositorios e nao sao acionados diretamente neste monorepositorio.

Use um unico runner executor para serializar os quatro componentes. O job `deploy-local` executa na ordem: validacao offline dos dois pacotes, conferencia das quatro configuracoes, plataforma, banco, migracoes, Auth e API. A entrega para na primeira falha. Os deploys devem consumir o artefato validado do mesmo commit, sem recompilar na maquina do runner. Falha de migracao exige investigacao; nao existe rollback automatico de DDL.

## 5. Habilitar somente depois das verificacoes

O owner/admin deve confirmar os planos Terraform sem alteracoes inesperadas, a validacao dos pacotes de API/Auth sem deploy, as ACLs e os checks do commit. Depois, em **Settings > Secrets and variables > Actions > Variables**, definir a variavel de repositorio `LOCAL_CD_ENABLED=true`. Esta e uma variavel de controle, nao uma credencial. 

Em Actions, selecione `Fase 3 CI e CD local`, Run workflow, branch `isac`, e acompanhe a matriz `validate` e depois `deploy-local`. Push em `isac` tambem dispara esse caminho. Para impedir novas entregas, volte a flag para `false`; isso nao interrompe automaticamente um deploy que ja comecou. Nao habilite jobs self-hosted para PRs.

Esta automacao entrega no laboratorio local. A branch `isac` entrega no mesmo cluster local; os exemplos dev/main dos workflows aninhados sao para futura separacao dos componentes. Homologacao e producao na AWS ainda nao foram provisionadas/validadas por esta etapa; permissao de push e CI verde nao comprovam esses deploys.
