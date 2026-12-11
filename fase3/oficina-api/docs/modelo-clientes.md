# Modelo de clientes e interface de autenticacao

A migracao `V003__cliente_status_e_auth_view.sql` prepara o cadastro para a autenticacao da Fase 3. A aplicacao continua proprietaria das migracoes do schema; a infraestrutura Banco provisiona o armazenamento e administrara os usuarios tecnicos e suas permissoes. Este documento descreve a interface SQL; nao afirma que a Function ou seu usuario ja foram implementados.

## Evolucao do cadastro

`public.clientes` recebe `status VARCHAR(16) NOT NULL DEFAULT 'ATIVO'`, limitado pela constraint `ck_clientes_status` aos valores `ATIVO` e `INATIVO`. Todos os registros existentes passam a ser lidos como `ATIVO`; inclusoes futuras que omitam a coluna tambem usam esse valor. A API deve validar e mapear o mesmo conjunto de valores. Inativacao e uma acao administrativa explicita, distinta do status das ordens de servico.

Nenhuma linha e removida ou recriada. IDs, documentos, unicidade de `documento`, dados de contato e relacionamentos existentes sao preservados. Nao e criado indice duplicado para CPF: a constraint `UNIQUE` de `clientes.documento`, definida em V001, ja cria seu indice B-tree.

```mermaid
erDiagram
    CLIENTES {
        bigint id PK
        varchar documento UK "CPF ou CNPJ normalizado"
        varchar nome
        varchar email
        varchar telefone
        varchar status "ATIVO ou INATIVO; NOT NULL"
    }
    AUTH_CLIENTES_V1 {
        bigint cliente_id "Alias de clientes.id"
        varchar cpf "Alias de documento; somente 11 digitos"
        varchar status "ATIVO ou INATIVO"
    }
    CLIENTES ||--o| AUTH_CLIENTES_V1 : "projecao logica por CPF; nao e FK"
```

O desenho mostra somente a evolucao do cadastro e sua projecao de autenticacao. A view nao e uma tabela materializada nem cria uma nova chave estrangeira. Os demais relacionamentos do dominio continuam no schema existente e deverao compor o ER integrado da Fase 3.

## Contrato SQL `public.auth_clientes_v1`

| Coluna | Origem | Regra |
|---|---|---|
| `cliente_id` | `clientes.id` | Identificador persistido usado no JWT e na autorizacao. |
| `cpf` | `clientes.documento` | Somente documentos que correspondam a `^[0-9]{11}$`. |
| `status` | `clientes.status` | Inclui tanto clientes ativos quanto inativos. |

O dominio atual normaliza e valida CPF/CNPJ antes de persistir. A view apenas seleciona o formato CPF de 11 digitos, excluindo CNPJ; nao substitui a validacao dos digitos verificadores. Importacoes ou escrita direta fora da aplicacao precisam preservar essa regra. A Function valida o CPF recebido, consulta a view com parametro e decide se o cliente esta `ATIVO`. Inativo e inexistente produzem a mesma resposta externa de autenticacao, conforme o contrato HTTP; nao filtrar inativos da view.

Exemplo logico de consulta parametrizada, sem concatenacao de entrada:

```sql
SELECT cliente_id, status
FROM public.auth_clientes_v1
WHERE cpf = $1;
```

Manter nomes e tipos dessa interface enquanto houver consumidor da versao 1. Mudancas incompativeis exigem nova interface e transicao coordenada.

## Permissoes e propriedade

A migracao nao cria usuario, nao atribui role e nao concede `SELECT` ao publico. Ela executa `REVOKE ALL ON public.auth_clientes_v1 FROM PUBLIC` para que default privileges permissivos nao exponham a nova view. O schema `public` e o nome do schema PostgreSQL; isso nao significa acesso publico aos dados.

No comportamento padrao de views PostgreSQL, o acesso a tabela subjacente e verificado com os privilegios do proprietario da view. O usuario da Function deve receber somente `CONNECT` no banco, `USAGE` no schema e `SELECT` nesta view, por um estagio posterior da infraestrutura Banco. Nao configurar a view como `security_invoker=true`, pois isso exigiria permissoes de leitura da tabela base para o consumidor. O proprietario da view precisa manter acesso a `clientes`; nao transferir sua propriedade para a role restrita da Function.

Ordem de bootstrap: usuario tecnico sem leitura -> migracao da aplicacao cria a view -> pipeline Banco concede acesso restrito na interface -> habilitacao da Function. Nao conceder `SELECT` em todas as tabelas, default privileges amplos, escrita ou acesso a senhas administrativas para contornar essa ordem. Permissoes especificas preexistentes e roles herdadas devem ser auditadas pela infraestrutura Banco; o `REVOKE PUBLIC` nao revoga privilegios individuais previamente atribuidos.

## Consulta e desempenho

A view projeta `documento` diretamente como `cpf`, sem aplicar funcao sobre a coluna nessa projecao. Assim, o PostgreSQL pode aproveitar o indice de unicidade de `documento` ao buscar por igualdade. O predicado de formato nao justifica criar outro indice equivalente.

Validacao planejada em PostgreSQL 16 e 18.4, com volume representativo e estatisticas atualizadas:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT cliente_id, status
FROM public.auth_clientes_v1
WHERE cpf = '52998224725';
```

O CPF acima e somente um exemplo de entrada, nao uma expectativa de cadastro existente. Uma tabela pequena pode usar `Seq Scan` por escolha correta do otimizador; nao forcar `enable_seqscan=off` como evidencia de desempenho. Registrar cardinalidade, tempo e buffers da consulta e confirmar uso do indice em carga representativa. Esta etapa apenas define essa verificacao; nao executa `EXPLAIN ANALYZE` automaticamente em producao.

## Rollout e compatibilidade

Executar V003 pelo runner versionado antes de implantar a aplicacao que mapeia `clientes.status` ou habilitar a Function. O DDL e compativel com PostgreSQL 16 e 18.4; isso nao autoriza downgrade dos volumes locais existentes. Usar bancos descartaveis separados para os testes das duas versoes.

A alteracao e aditiva, mas `ALTER TABLE` ainda precisa adquirir lock: planejar a janela e os timeouts do runner, especialmente com transacoes longas. A transacao e o historico de versoes sao controlados pelo runner. Nao editar V003 depois de aplicada; qualquer correcao posterior usa outra migracao.

Uma volta temporaria ao binario anterior pode manter coluna e view no banco. Nao ha rollback destrutivo automatico: remover coluna, constraint ou view exige confirmar ausencia de consumidores, revogar permissoes e planejar preservacao dos estados de inativacao. Nao destruir banco/PVC nem refazer tabelas para desfazer esta migracao.
