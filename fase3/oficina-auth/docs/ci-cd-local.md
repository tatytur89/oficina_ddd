# CI/CD do Auth para Kubernetes local

Os arquivos deste projeto preparam CI e entrega automatica para o laboratorio local.
Isso nao afirma que os repositorios GitHub, o runner ou a variavel de habilitacao ja
estejam configurados remotamente. Deploy na nuvem permanece em etapa posterior.

## Fluxo por commit

O workflow `.github/workflows/ci.yml` executa em PR e push para `dev`/`main`, alem
do acionamento manual. O job de verificacao usa runner hospedado Linux e:

1. Valida o OpenAPI e os gates de release com testes Python sem infraestrutura.
2. Executa `mvn verify` com Java 21, produzindo `target/oficina-auth.jar`.
3. Constroi imagem `oficina-auth:sha-<commit-completo>` sem credenciais de runtime.
4. Exporta `image.tar`, JAR, `manifest.json` e `checksums.sha256`.
5. Valida novamente a release antes de publicar o artifact `auth-release-<commit>`.

O artifact de release so e publicado se todos esses passos passarem. Relatorios
de testes podem ser publicados mesmo quando um teste falha; nao sao uma release.
O manifesto identifica componente, origem Git, tag, image ID e SHA256 dos payloads.
O validador confere tambem tag/config/image ID dentro do archive Docker, sem extrair
arquivos. Nao ha chaves PEM, arquivos `.env`, kubeconfigs ou senhas no artifact.

## Habilitar a entrega local

O job de CD depende da verificacao bem-sucedida, baixa o artifact da mesma execucao
e exige `vars.LOCAL_CD_ENABLED == 'true'`. Sem essa variavel, o CD fica **ignorado**;
isso nao significa que um deploy tenha ocorrido. PR nunca executa o job local.
Push/merge e acionamento manual so entregam quando a referencia e `dev` ou `main`.

Preparar um runner confiavel com os labels `self-hosted`, `Windows`, `X64` e
`oficina-fase3`, Python 3.12, Docker Desktop com Linux containers, kind e kubectl no
PATH da conta do runner. O cluster novo `oficina-local-fase3`, banco, reader e chaves
precisam existir; este CD nao cria nem adota infraestrutura.

Configurar `OFICINA_LOCAL_AUTH_CONFIG` no ambiente da conta/processo que executa o
runner e reiniciar o runner depois da configuracao. O valor aponta para um JSON
privado com caminhos absolutos, por exemplo:

```json
{
  "kubeconfig": "C:/Projetos/oficina-infra-kubernetes/local/cluster/.generated/kubeconfig",
  "context": "kind-oficina-local-fase3",
  "database_config": "C:/OficinaPrivado/auth-reader.env",
  "key_directory": "C:/OficinaPrivado/auth-keys"
}
```

Esse exemplo contem somente caminhos. O arquivo de reader contem a credencial
restrita a `auth_clientes_v1`; a pasta de chaves contem `private.pem` e `public.pem`.
Proteger os arquivos por ACL da conta do runner. Nao criar esses dados no checkout,
em artifacts ou em argumentos de linha de comando. A variavel nao e uma descoberta
automatica de repositorios vizinhos: os quatro inputs sao explicitos.

O deploy confere a origem e checksums antes de carregar a imagem. Confere tambem
o owner marker, root, Engine ID, IDs dos dois nos, API loopback e contexto dedicado.
Depois de `docker load`, o image ID precisa coincidir com o manifesto. O helper
recebe a tag exata, carrega-a no kind, atualiza Secrets pelo stdin e provoca rollout
por hash do runtime/chaves/image ID. Nenhum valor secreto e impresso.

As entregas locais de `dev` e `main` usam o mesmo laboratorio, serializadas sem
cancelar deploy em andamento. Isso nao simula isolamento real de homologacao e
producao; essa separacao sera feita na etapa de nuvem.

O runner local deve executar apenas codigo revisado e confiavel: proteger `main`,
usar PR obrigatorio e checks antes do merge, e proteger tambem `dev` quando ela
puder disparar CD. A configuracao do workflow nao aplica essas regras no GitHub
automaticamente. Um autor que possa alterar o codigo implantado tambem controla
o codigo executado pelo runner; revisar alteracoes de workflows e scripts.

## Validacao sem deploy

```powershell
python scripts/deploy_release.py --release-dir target/release --expected-commit <SHA-completo> --validate-only
```

`--validate-only` nao chama Docker/kubectl nem le a configuracao privada. Falha se
o commit esperado, imagem ou qualquer checksum nao corresponder. O gate valida o
artifact, nao declara que a maquina esteja pronta para deploy.

## Snapshot local antes dos primeiros commits

Os projetos preparados localmente podem ainda nao ter HEAD Git. Nessa situacao,
nao inventar um SHA de commit. Depois de executar os testes/build Java, usar uma
saida nova e o modo explicito:

```powershell
python scripts/package_release.py --local-snapshot --build-image --output target/release-snapshot
python scripts/deploy_release.py --release-dir target/release-snapshot --allow-local-snapshot --validate-only
```

O snapshot calcula SHA256 dos arquivos fonte permitidos, excluindo outputs,
credenciais e chaves. O manifesto usa `source.kind=snapshot`, `git_sha=null` e
revision de 64 caracteres; a tag e `oficina-auth:local-<12-caracteres>`. Um deploy
manual desse artifact exige `--allow-local-snapshot` sem `--expected-commit`, alem
da configuracao privada e ownership corretos. GitHub Actions rejeita snapshots
mesmo se esse override for fornecido. Depois de publicar commits reais, CI/CD usa
somente o modo Git com SHA completo e checkout limpo.
