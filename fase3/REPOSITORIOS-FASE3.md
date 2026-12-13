# Repositorios independentes da Fase 3

Os quatro projetos foram publicados como repositorios publicos na conta `isac-C-S`, a partir dos fontes versionados do commit `2a860f6a34bd05ed7399c8bb9268d25be1157b95` do repositorio original. Nao foi exportado o historico do monolito, configuracoes privadas, state, artefatos de build ou configuracao pessoal de desenvolvimento.

| Projeto | Repositorio | Publicacao por PR |
| --- | --- | --- |
| Aplicacao | [oficina-api](https://github.com/isac-C-S/oficina-api) | [PR 1](https://github.com/isac-C-S/oficina-api/pull/1), merged apos CI |
| Function | [oficina-auth](https://github.com/isac-C-S/oficina-auth) | [PR 1](https://github.com/isac-C-S/oficina-auth/pull/1), merged apos CI |
| Infra Kubernetes | [oficina-infra-kubernetes](https://github.com/isac-C-S/oficina-infra-kubernetes) | [PR 1](https://github.com/isac-C-S/oficina-infra-kubernetes/pull/1), merged apos CI |
| Infra Banco | [oficina-infra-database](https://github.com/isac-C-S/oficina-infra-database) | [PR 1](https://github.com/isac-C-S/oficina-infra-database/pull/1), merged apos CI |

## Protecao e fluxo

Cada repositorio tem `main` como branch padrao e uma branch `dev` com a versao publicada. A `main` exige Pull Request, checks CI atualizados e resolucao das conversas; as regras tambem se aplicam ao administrador. Force push e exclusao da branch estao desabilitados. O bootstrap inicial criou apenas o README; os fontes completos entraram por PR, sem push direto na main.

Checks obrigatorios: API `verify`/`postgres-flows`; Auth `verify`/`cloud-static`; Banco `monitor-validation` e validacoes local/cloud; Kubernetes `gateway-static`, `observability-static` e seis roots Terraform. Os checks das quatro publicacoes foram aprovados antes dos merges.

Os links entre projetos foram adaptados para os novos repositorios. Referencias historicas de CI/arquitetura integrada continuam apontando para o original. O default OIDC de entrega da API no export Kubernetes foi adaptado para `isac-C-S/oficina-api`; exemplos incluem os IDs publicos do novo repositorio. Nenhuma role, segredo, flag de CD ou infraestrutura AWS foi criada por esta publicacao.

## Acesso da avaliacao

Convites de colaborador foram enviados a `soat-architecture` nos quatro repositorios. No momento da verificacao, todos estavam **pendentes de aceite**. Os repositorios publicos ja podem ser lidos, mas convite pendente nao equivale a colaboracao aceita. A confirmacao final para o PDF deve aguardar o aceite da conta avaliadora.

O GitHub recusou a permissao de colaborador somente leitura nesses repositorios pessoais; os convites foram emitidos com permissao de escrita, sem administracao. A main permanece protegida por PR/CI inclusive para colaboradores. Nao foram enviados pedidos de revisao ou mensagens adicionais ao avaliador.

O repositorio original e sua branch `isac` permanecem preservados. Atualizacoes futuras dos projetos independentes devem seguir `dev` -> PR -> `main`; alteracoes posteriores no original nao sao sincronizadas automaticamente com os quatro repositorios.
