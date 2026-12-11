# Quatro projetos locais - etapa 2

Estado: estrutura local e CI inicial; publicação de repositórios e CD em nuvem ainda pendentes. A Function e a autenticação por CPF continuam nas etapas 3 a 5.

## Preparar

Requisitos de geração: Python 3.11+ e Git. Na raiz deste projeto:

```powershell
python scripts/prepare_fase3_workspace.py --destination ../oficina-fase3-workspace
```

O destino precisa não existir e ficar fora deste checkout. A geração não sobrescreve um workspace anterior, não executa deploy e não altera estados ou recursos. Para gerar outra fotografia, use outro destino.

São criados quatro repositórios Git independentes, branch inicial `dev`, sem commits e sem remotes:

```text
oficina-fase3-workspace/
  workspace.json
  oficina-api/
  oficina-auth/
  oficina-infra-kubernetes/
  oficina-infra-database/
```

O manifesto registra o commit de origem e o SHA-256 dos arquivos efetivamente exportados, incluindo documentos/contratos locais ainda não commitados. Ele descreve uma fotografia; futuras alterações nos projetos separados não são sincronizadas automaticamente ao monorepo ou entre si. Os READMEs específicos de cada projeto são as instruções de execução para esse layout.

O gerador copia fontes por lista positiva e exclui credenciais reais, `mail.env`, kubeconfigs, `.terraform`, providers binários, planos, estados, logs e arquivos de agentes. Somente exemplos com placeholders são distribuídos. A configuração SMTP de avaliação do monorepo não é exportada.

## Validação por projeto

| Projeto | Verificação inicial | Limite |
|---|---|---|
| API | Maven verify, imagem Docker, pacote SQL e Compose independente | Conserva os fluxos atuais; ainda sem autenticação de cliente |
| Auth | Contrato OpenAPI, referências internas e estrutura do CI | Não existe Function implementada, pacote de runtime ou deploy nesta etapa |
| Infra Kubernetes | Terraform fmt/init sem backend/validate das raízes locais e cloud | Não provisiona nuvem nem importa estados existentes |
| Infra Banco | Terraform fmt/init sem backend/validate; banco local sem Job de schema | As migrações pertencem à API e não são procuradas em diretórios vizinhos |

Os quatro CIs iniciais usam apenas os arquivos do próprio projeto e não executam apply em PR. A publicação no GitHub, regras de branches e CD automático serão configurados em etapas posteriores.

## Execução local que preserva a base

Em `oficina-api`, seguir o README para gerar novas credenciais locais, preparar o pacote de migrações e executar Docker Compose. O Compose usa o projeto/volume `oficina-fase3-local` e porta 18089 por padrão; reexecuções retomam o laboratório. Para outro workspace simultâneo, escolher nome distinto com `docker compose -p <nome>` em todos os comandos e outra `API_PORT`. SMTP desabilitado e nenhuma dependência de Vault. PostgreSQL 16 é o baseline novo; não reutilizar volume de PostgreSQL 18 nem fazer downgrade do volume legado.

Para testar Kubernetes, criar explicitamente outro cluster com as instruções de `oficina-infra-kubernetes` e fornecer o kubeconfig ao projeto Banco. Não reutilizar/adotar o cluster legado por coincidência de nome. O kubeconfig fica fora dos repositórios publicados. A integração Function/gateway/API será completada nas próximas etapas, usando os contratos já definidos.

O pacote de migrações é produzido por `oficina-api/scripts/package_migrations.py`, com SQL, runner e manifesto de hashes. O banco apenas publica endpoint/configuração; o fluxo da aplicação deve aplicar o pacote antes de iniciar uma API com schema novo. No Compose novo isso já é feito pelo serviço `migrations`.

## Continuidade

Os novos projetos não herdaram o histórico Git automaticamente. O checkout original e seu histórico continuam preservados. Antes de publicar, decidir se será feita importação de histórico por projeto ou início do histórico a partir desta fotografia. Nenhum repositório remoto é criado pelo gerador.

Não aplicar os novos roots Terraform sobre recursos antigos sem migração/importação revisada de state. Os estados existentes ainda pertencem às raízes legadas. O CI/local provisório desta etapa não substitui os quatro CDs de homologação/produção exigidos na entrega final.
