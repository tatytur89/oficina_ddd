# Organizacao dos quatro projetos

A preparacao da etapa 2 foi concluida e os projetos evoluiram desde o scaffold inicial. Nesta branch, os fontes atuais estao em `fase3/oficina-api`, `fase3/oficina-auth`, `fase3/oficina-infra-kubernetes` e `fase3/oficina-infra-database`. A raiz do repositorio conserva a Fase 2.

Use o [README atual deste componente](../../README.md) para executar a versao publicada. O gerador inicial e seus templates nao sao o caminho de instalacao desta entrega: nao regenerar os projetos a partir daquele snapshot antigo.

A [matriz de entrega](../../../REQUISITOS-E-ENTREGA.md) distingue implementacao local validada, arquitetura alvo e pendencias externas. Quatro diretorios ainda nao representam quatro repositorios remotos independentes.

## Contratos de integracao

- A plataforma cria e possui a rede/cluster; o banco recebe o kubeconfig e o contexto explicitamente.
- Infra Banco publica outputs explicitos. O schema e as migracoes pertencem a API, que aplica seu pacote antes do rollout.
- Auth recebe a credencial do leitor restrito e suas chaves separadamente. Nao usa a senha administrativa da API.
- API e Auth publicam pacotes com identificador de origem, checksums e identidade da imagem. O CD valida o pacote antes de usar configuracao privada.
- Os scripts nao procuram repositorios vizinhos automaticamente. Configuracoes, outputs e artefatos sao fornecidos por caminho/argumento explicito.

## Ambientes existentes

O laboratorio foi validado em Compose e em um cluster kind separado. States, kubeconfigs, chaves, configuracoes privadas e caches ficam fora dos arquivos versionados. Nao copiar ou mover states para um novo checkout, nem tentar adotar automaticamente os recursos existentes; a propriedade da instalacao depende do root persistente e de seus identificadores.

A automacao remota da raiz executa o CI dos quatro componentes na branch `isac`. O CD local depende de runner privado e habilitacao administrativa. A arquitetura AWS, os ambientes de homologacao/producao e a entrega dos quatro remotos permanecem etapas distintas da validacao local.
