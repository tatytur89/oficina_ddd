# Leitor local da autenticacao

O script `scripts/configure_local_auth_reader.py` prepara um usuario PostgreSQL restrito para a Function local. Ele pertence a infraestrutura Banco; nao consulta diretorios de oficina-api/oficina-auth, nao executa migracoes e nao provisiona nuvem. Nao exige Vault.

## Pre-requisitos e escopo

- Python 3.11+, Git e Docker no PATH.
- PostgreSQL **16** do projeto Compose `oficina-fase3-local`, servico `postgres`, em execucao.
- Migracoes da API ja aplicadas, incluindo V003 e a view `public.auth_clientes_v1` com `cliente_id`, `cpf`, `status`.
- Nome/ID do container e nome da rede Docker escolhidos explicitamente. A rede precisa conter o alias `postgres` desse container; nenhum nome de rede e inferido de outro repositorio.
- Um diretorio privado para o arquivo de configuracao. Dentro de um repositorio Git o arquivo precisa estar ignorado e nao rastreado.

Este bootstrap aceita apenas o laboratorio Compose novo. Recusa o cluster kind, o PostgreSQL legado, outro projeto Compose, outro servico ou versao diferente de PostgreSQL 16. Nao altera senha do administrador, dados de clientes ou volumes.

## Executar

Inspecione os nomes com `docker ps` e `docker network ls`, sem imprimir `docker inspect` completo em logs compartilhados: metadados do container incluem variaveis de ambiente. Informe os valores verificados nos argumentos abaixo.

Na raiz deste projeto:

```powershell
New-Item -ItemType Directory -Path .local -Force | Out-Null
python scripts/configure_local_auth_reader.py `
  --container oficina-fase3-local-postgres-1 `
  --network oficina-fase3-local_default `
  --output .local/secret.env
```

Os nomes acima sao exemplos explicitos do Compose padrao. Nao substituir um container nao verificado por outro para contornar uma recusa do script. O nome de role padrao e `oficina_auth_reader`; `--role outro_nome_local` cria outro usuario novo quando necessario.

O arquivo `.local/secret.env` e ignorado pela regra `**/secret.env` deste projeto. Seu conteudo e:

```dotenv
JDBC_DATABASE_URL=jdbc:postgresql://postgres:5432/oficina_db
DB_USERNAME=<role criada>
DB_PASSWORD=<valor aleatorio gerado>
```

Inicie a Function com `--env-file` apontando para esse arquivo e `--network` igual a rede selecionada no bootstrap. Nao copie a senha para argumentos CLI, README, Terraform outputs ou Git. O JDBC usa o alias `postgres` somente dentro da rede validada; nao e um endpoint publico.

## Permissoes e validacao

O script gera uma senha aleatoria, usa um verificador SCRAM-SHA-256 no SQL enviado por stdin e nao imprime stdout/stderr do `psql`. A administracao usa o `POSTGRES_USER` do container pela conexao interna local, sem senha administrativa nos argumentos.

A nova role recebe LOGIN, CONNECT em `oficina_db`, USAGE no schema `public` e SELECT apenas na view de autenticacao. Nao recebe superusuario, criacao de banco/role, replicacao, bypass RLS ou memberships. `default_transaction_read_only=on` e uma protecao adicional; quem impede escrita sao os privilegios de objetos, nao essa configuracao isolada.

Antes do COMMIT, `SET ROLE` executa leitura da view e verifica ausencia de acesso a outras relacoes/sequencias de `public`, ausencia de escrita na view e de CREATE no schema. Privilegios inesperados herdados de PUBLIC fazem a transacao falhar; o script nao revoga privilegios globais de outros usuarios para adaptar o ambiente. Nao imprime CPF nem dados retornados da view.

Como em qualquer role PostgreSQL, PUBLIC ainda pode conceder privilegios de sistema/padrao, como conexao a outros bancos ou funcoes built-in. O contrato aqui e leitura restrita dos objetos de negocio do schema `public` deste laboratorio, nao isolamento completo de todos os objetos do cluster PostgreSQL. O bootstrap de producao precisara revisar grants, herancas e funcoes SECURITY DEFINER existentes.

No POSIX o arquivo nasce com modo 0600. No Windows o script consulta o SID do usuario atual com `whoami` e usa `icacls` para remover heranca e conceder controle somente a esse usuario antes de gravar a senha; falha na ACL interrompe antes do DDL. Use ainda um diretorio privado, fora de compartilhamentos. Os arquivos gerados nao possuem expiracao automatica nem sao enviados para a nuvem.

## Reexecucao e falhas

O script recusa qualquer arquivo de saida ja existente antes de acessar o banco e recusa qualquer role ja existente antes do DDL. Nao assume propriedade de contas antigas e nao faz rotacao automatica. Para trocar credenciais, use um procedimento coordenado de administracao ou crie uma nova role de teste com outro nome e outro arquivo; nao remova contas/volumes para fazer o comando passar.

O arquivo privado e reservado e gravado antes do DDL para nao sobrescrever configuracao nem criar usuario sem destino para sua credencial. Se a confirmacao do banco falhar ou a conexao cair, o arquivo e mantido e o comando termina com erro: confira a existencia da role antes de qualquer nova tentativa. As operacoes SQL ficam em uma transacao e os timeouts nao geram logs com a senha pelo script.

A integracao local do leitor, Auth e API foi validada em Compose e no cluster isolado. Esse procedimento nao comprova conectividade Lambda/RDS, IAM ou entrega automatica em nuvem, que continuam pendentes.
