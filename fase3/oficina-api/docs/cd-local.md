# Release e CD Kubernetes local

## Validacao local executada

Em 11/12/2026, os quatro workflows passaram no actionlint. Foram construidos e validados pacotes reais da API e do Auth, com origem `snapshot` explicita, e ambos foram implantados pelo novo caminho de CD no cluster isolado. A verificacao integrada confirmou tags esperadas, identificador do snapshot da API, migracoes/checksums, replicas, HPA/metricas, CPF/JWT/autorizacao, probes privados e preservacao dos nodes legados. O Auth tambem passou novamente no Maven verify.

Os wrappers Terraform executaram planos locais sem apply: cinco recursos sem mudancas e hashes dos tres states preservados nas verificacoes finais. Ainda nao houve execucao remota de GitHub Actions: publicar os quatro repositorios, registrar o runner e configurar `LOCAL_CD_ENABLED` continuam pendentes. Nenhum commit foi criado para a validacao local.

Evidencia regeneravel: `target/etapa9-kubernetes-check.log`, `target/kubernetes-local-deploy.json` e `target/release-local-final/manifest.json`. O conteudo de `target`, a configuracao privada e os states ficam fora do Git.

O CI verifica Java/cobertura, cinco fluxos PostgreSQL isolados, sintaxe Python e renderização Kustomize. Somente após ambos os jobs passarem, o job `release` reutiliza o JAR testado, constrói `Dockerfile.runtime` sem executar Maven e publica um artefato do GitHub Actions. Não publica imagem em registry nem cria infraestrutura AWS.

O pacote contém `manifest.json`, `checksums.sha256`, `oficina-api.jar`, `image.tar` e `oficina-migrations.tar.gz`. O manifesto relaciona commit, tag, ID imutável da imagem e SHA-256 dos bytes de cada payload. A migração tem manifesto próprio; o deploy valida também seu conteúdo, caminhos e origem. Checksums detectam corrupção; a confiança na origem depende do artefato do mesmo workflow e das permissões do repositório, não constituindo assinatura criptográfica.

## Habilitar automação

1. Registrar runner privado Windows X64, atualizado para suportar as versões atuais dos actions Node 24, com label `oficina-fase3`. Instalar Python 3.12, Docker Desktop, kind e kubectl no PATH da conta do runner. Não habilitar o runner para PRs de colaboradores não confiáveis.
2. Preparar previamente o cluster `oficina-local-fase3`, context `kind-oficina-local-fase3`, banco, Auth, chaves, usuário leitor e secrets. O CD da API não provisiona esses recursos nem altera o cluster legado.
3. Criar fora do repositório um JSON privado conforme exemplo abaixo. Definir `OFICINA_LOCAL_API_CONFIG` no ambiente do processo/serviço do runner e reiniciá-lo. O kubeconfig deve apontar exclusivamente ao cluster local esperado.
4. Definir a variável de repositório `LOCAL_CD_ENABLED=true`. Push em `dev` ou `main` passa pelos gates e dispara CD. `workflow_dispatch` nessas branches também pode executar; PRs nunca executam release/CD. Proteger essas branches antes de habilitar o runner.

```json
{
  "kubeconfig": "C:/CAMINHO-PRIVADO/kubeconfig",
  "context": "kind-oficina-local-fase3",
  "database_outputs": "C:/CAMINHO-PRIVADO/database-outputs.json",
  "api_env_file": "C:/CAMINHO-PRIVADO/api.env"
}
```

O deploy verifica checksums, proveniência do commit e ID da imagem antes de carregar o Docker tar. Em seguida aplica migrações e aguarda rollout no namespace `oficina-fase3`, sem rebuild. O grupo de concorrência serializa deployments da API nesse cluster. A automação Auth tem configuração separada; alterações de contratos entre componentes exigem coordenação e não são transações entre repositórios. Evidência sem credenciais: `target/kubernetes-local-deploy.json`. Não há rollback automático de DDL; em falha de migração ou rollout, investigar antes de promover outra release.

## Validação local sem inventar commits

Os projetos extraídos podem ainda não ter HEAD. Nesse caso o snapshot é explicitamente diferente de uma release Git. Depois de testar e gerar o JAR:

```powershell
python scripts/package_release.py --local-snapshot --build-image --output target/release-local
python scripts/deploy_release.py --release-dir target/release-local --allow-local-snapshot --validate-only
# Deploy real exige a configuração privada e remove somente --validate-only:
python scripts/deploy_release.py --release-dir target/release-local --allow-local-snapshot
```

O snapshot usa SHA-256 dos fontes selecionados, excluindo caches, arquivos de ambiente e chaves, com `git_sha=null` e imagem `local-<12 caracteres>`. Não comprova que o JAR foi recompilado a partir desses fontes: o operador deve executar os gates antes de empacotar. O CI usa exclusivamente HEAD Git confirmado, tag `sha-<commit>` e nunca autoriza snapshots. `--validate-only` não consulta Docker/Kubernetes nem lê a configuração privada.

Versões consultadas nos releases oficiais: [checkout](https://github.com/actions/checkout/releases/tag/v7.0.1), [setup-java](https://github.com/actions/setup-java/releases/tag/v6.3.0), [setup-python](https://github.com/actions/setup-python/releases/tag/v7.1.0), [upload-artifact](https://github.com/actions/upload-artifact/releases/tag/v7.0.2), [download-artifact](https://github.com/actions/download-artifact/releases/tag/v8.0.2).

O runner usa Windows PowerShell 5.1; PowerShell 7 nao e obrigatorio. Tanto dev quanto main apontam para o mesmo ambiente LOCAL, serializado pelo grupo de concorrencia; nao representam homologacao e producao separadas. Esses ambientes na nuvem continuam pendentes.

