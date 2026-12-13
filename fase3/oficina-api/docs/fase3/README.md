# Arquitetura e contratos da Fase 3

Estado atual: [arquitetura implementada e alvo de nuvem](../../../ARQUITETURA-ATUAL.md). Os trechos de planejamento abaixo preservam contexto original; Auth/JWT, historico, gateway local e observabilidade Kubernetes ja foram implementados. Nuvem, quatro repositorios remotos e CD habilitado continuam pendentes.

Este diretorio preserva os contratos e as decisoes de arquitetura iniciados na etapa 1, a partir de `main c0921ea`. As secoes de nuvem descrevem a arquitetura alvo; nao sao comprovacao de recursos provisionados.

A implementacao local evoluiu desde esse planejamento. O estado atual, as evidencias e as pendencias estao na [matriz de entrega](../../../REQUISITOS-E-ENTREGA.md) e no [README executavel deste componente](../../README.md). Os quatro projetos estao publicados como diretorios de um unico repositorio, conforme a organizacao desta branch.

## Documentos

- [RFC 001: integração e responsabilidades](rfc-001-integracao.md).
- [ADR 001: autenticação e autorização](adr-001-autenticacao.md).
- [Contrato OpenAPI da Function](contratos/autenticacao.openapi.yaml).
- [Preparação dos quatro projetos locais - etapa 2](workspace-local.md).
- [Componentes e visão de nuvem](diagramas/componentes.mmd).
- [Sequência de autenticação e abertura de OS](diagramas/autenticacao-abertura-os.mmd).

As decisões deste diretório prevalecem como alvo da Fase 3 apenas nos assuntos que alteram explicitamente. Não substituem o funcionamento atual antes das respectivas implementações.

## Reaproveitamento e limites

Preservar a aplicação Hexagonal, os fluxos de OS, login administrativo, PostgreSQL, runner de migrações, Dockerfile, kind, Traefik, HPA, probes e testes existentes. O Terraform EKS/VPC/RDS é a base da nuvem. A aplicação continua um único serviço de negócio; quatro repositórios não implicam dividir os casos de uso em microsserviços.

Cancelamento e exclusão manual de OS ficam fora desta etapa. A fila continua omitindo finalizadas e entregues. SMTP existente será instrumentado; uma segunda Function de notificações não é assumida como requisito obrigatório, pois o detalhamento do edital especifica Function para autenticação, embora cite notificações no contexto.

## Quatro projetos e propriedade dos recursos

Os nomes abaixo identificam os quatro projetos existentes. Sua publicacao como quatro repositorios remotos independentes permanece pendente.

| Projeto | Responsabilidade exclusiva | Interface para os demais |
|---|---|---|
| `oficina-auth` | Function, código CPF/JWT, chaves/JWKS e Terraform/deploy da Function | OpenAPI, versão do contrato JWT, ARN da Function e endereço local |
| `oficina-infra-kubernetes` | VPC/sub-redes, cluster, entrada/gateway, addons, HPA de referência e infraestrutura de observabilidade | IDs da rede, contexto/endpoint do cluster, endereço do gateway e coletores |
| `oficina-infra-database` | Banco gerenciado, parâmetros, backups, usuários técnicos e regras de acesso ao banco | Endpoint, nome do banco, referências de credenciais e permissões de leitura da Function |
| `oficina-api` | Dominio, APIs, migrations, manifests/HPA da API e contrato das metricas de negocio | Imagem por SHA, pacote de migrations e instrumentacao; provisionamento dos dashboards/regras pertence a infra Kubernetes |

Infra Kubernetes cria a rede uma única vez; infra Banco consome seus outputs. Function consome rede/endpoint e credencial de leitura, sem criar outro banco. O repositório Banco não lê `../oficina-api/src/...`: o schema é aplicado por um Job do fluxo da aplicação, com pacote de migrações versionado. O banco precisa estar disponível antes desse Job; a Function só é habilitada após o schema compatível.

Regras de rede do banco pertencem à infra Banco. Ela concede acesso a grupos técnicos declarados para aplicação e Function, evitando dependência circular de um grupo criado somente durante o deploy da Function. Cada recurso Terraform possui um único dono.

Bootstrap de permissões SQL: infra Banco cria o usuário técnico sem acesso de leitura -> Job da aplicação cria `auth_clientes_v1` -> estágio de permissões da pipeline Banco concede SELECT somente nessa interface -> deploy da Function é habilitado. O estágio de permissões é acionado pelo orquestrador de homologação/produção após o Job de migração confirmar a versão do schema. Não conceder SELECT em todas as tabelas nem default privileges amplos para contornar essa ordem. A remoção de permissões também pertence à infra Banco.

## Status e identidade do cliente

Na etapa 3 desta API, foi implementado `status` no cliente: `ATIVO` ou `INATIVO`, diferente de `StatusOS`. Novos clientes e registros existentes recebem `ATIVO` na migração inicial, preservando o cadastro atual. A inativação passa a ser uma ação administrativa explícita; não inferir inatividade a partir de OS, e-mail ou ausência de atendimento.

CPF será normalizado para 11 dígitos e validado pelos dígitos verificadores. CNPJ continua permitido no cadastro atual, mas não autentica nesse contrato CPF. A Function consulta uma interface de leitura `auth_clientes_v1` no PostgreSQL, contendo apenas `cliente_id`, `cpf` normalizado e `status`, mantida pelas migrações da aplicação. Linhas de CNPJ não aparecem nessa interface.

O usuário técnico da Function tem apenas conexão, uso do schema e SELECT nessa interface, sem escrita, acesso a senhas administrativas ou outras tabelas. O plano SQL da consulta deve aproveitar a unicidade/índice do documento; confirmar com EXPLAIN na etapa do modelo. A interface estável evita acoplar a Function a todas as entidades JPA.

Em requisições protegidas do cliente, a aplicação confirma que o cliente identificado ainda existe e está ativo. Inativação bloqueia novas requisições mesmo com JWT ainda não expirado; não desfaz operações já confirmadas. Sem acesso ao banco, falhar com 503, nunca liberar acesso por ausência de consulta.

## Permissões HTTP planejadas

Na implementação, aplicar autorização no servidor; campos enviados pelo cliente não constituem identidade. Negar por padrão rotas não autorizadas ao perfil.

| Operação | Administrador | Cliente autenticado |
|---|---|---|
| `POST /api/v1/ordens-servico` | Para cliente e veículo válidos | Somente com `clienteId` igual ao JWT e veículo pertencente ao mesmo cliente |
| `GET /api/v1/ordens-servico/{id}` | Permitido | Somente OS própria; inexistente ou de terceiro retorna 404 |
| `GET /api/v1/ordens-servico/cliente/{clienteId}` | Permitido | Somente ID do próprio cliente; ID de terceiro retorna 403 |
| `GET /api/v1/veiculos/cliente/{clienteId}` | Permitido | Somente ID do próprio cliente; ID de terceiro retorna 403 |
| GET de lista/detalhe de serviços | Permitido | Permitido para seleção de serviços |
| Fila geral, filtros globais, estoque/peças, diagnóstico, orçamento, transições, exclusão manual e criação/alteração/exclusão de clientes/veículos/serviços | Permitido conforme regras de negócio existentes | Negado (403) |

Os corpos e caminhos atuais de abertura são preservados. Para perfil cliente, `clienteId` diferente do JWT retorna 403; veículo inexistente ou não pertencente ao cliente retorna 404 antes de criar a OS. Serviços/peças válidos e valores continuam sendo resolvidos no servidor, como hoje.

Permanecem públicos por decisão explícita: login administrativo, token CPF, JWKS, Swagger e consulta de versão. Healthchecks são acessíveis internamente ao Kubernetes e não publicados pelo gateway de nuvem. Acompanhamento/aprovação/recusa/avaliação existentes mantêm a chave própria da OS; não passam a aceitar qualquer chamada sem chave apenas por serem públicos. O callback externo de orçamento continua validando chave e versão. Essa compatibilidade não concede permissões administrativas ao cliente.

## Ambientes e infraestrutura

| Aspecto | Local | Homologação | Produção |
|---|---|---|---|
| Branch de deploy | Desenvolvimento local | `dev` | `main` |
| Aplicação | kind existente | Kubernetes em nuvem | Kubernetes em nuvem, isolado de homologação |
| Autenticação | Mesma Function via runtime/emulador HTTP local | Function gerenciada | Function gerenciada |
| Banco | PostgreSQL descartável para testes; preservar banco existente | Banco gerenciado próprio | Banco gerenciado próprio |
| Entrada | Traefik | API Gateway HTTP e entrada privada do Kubernetes | API Gateway HTTP e entrada privada do Kubernetes |
| Configuração | Segredos de teste/ambiente local | Credenciais, chaves e estado próprios | Credenciais, chaves e estado próprios |

AWS é a escolha técnica inicial pelo Terraform EKS/RDS já existente, não uma imposição do edital. Alvo: Lambda para autenticação e API Gateway HTTP integrando Lambda e aplicação via VPC Link/ALB interno. Reusar AWS Load Balancer Controller; não expor o serviço de negócio diretamente à internet. Toda autorização continua também na aplicação. A porta HTTP local da Function implementa o mesmo contrato externo, com adaptador de evento Lambda específico na nuvem.

Primeiro provisionamento: plataforma/rede -> banco -> migração da aplicação -> Function/API -> rotas do gateway -> teste externo. A infra Kubernetes terá estados distintos de plataforma e entrada por ambiente: plataforma não depende da Function; entrada consome seus outputs após seu deploy, sem ciclo de criação. Não acessar automaticamente outros repositórios pela branch mais recente: consumir outputs/artefatos versionados.

Usar PostgreSQL 16 como baseline comum dos novos ambientes, compatível com a raiz RDS existente. O banco local 18.4 permanece preservado; não realizar downgrade de volume. Até uma transição planejada, executar testes de compatibilidade em 16 e no ambiente 18.4 existente. A validação da versão suportada no provedor ocorre antes de provisionar nuvem.

Estados Terraform remotos, separados por projeto/raiz/ambiente, com criptografia e locking. Pipelines usam identidade federada e permissões limitadas. Não transportar valores secretos em outputs públicos ou artefatos. Vault local existente é opcional para o laboratório; testes descartáveis e CI usam credenciais efêmeras. Inicialização/unseal manual do Vault não fará parte do CD obrigatório.

Os nomes de branches são uma convenção do projeto. O edital exige homologação e produção, mas não determina seus nomes. Todos os quatro repos terão PR obrigatório e bloqueio de push direto em `main`; CI em PR não faz apply. Deploy automático ocorre após push/merge na branch do ambiente, usando a versão aprovada, com prevenção de execuções concorrentes sobre o mesmo estado.

## Observabilidade: contratos iniciais

Usar OpenTelemetry com propagação W3C `traceparent`/`tracestate`; não incluir identidade em baggage. Logs JSON: `timestamp` UTC, `level`, `service`, `environment`, `message`, `trace_id` e `span_id` quando houver span. CPF, tokens, senhas, destinatários e corpos de autenticação não aparecem nos logs, traces ou labels.

Stack local implantada: Collector, Prometheus, Grafana, Loki e Tempo no Kubernetes, com Auth/banco/gateway e kubelets instrumentados. Alertmanager/webhook entregam alertas internamente; nao ha canal externo. A configuracao Compose permanece separada. A nuvem ainda e alvo. Emissao de token e chamada posterior a API podem ser traces distintos; JWT nao carrega contexto de trace.

Registrar transições de OS na mesma transação da mudança, usando instantes UTC, status de origem/destino e duração dos intervalos. Reentradas em diagnóstico são intervalos novos; replay idempotente não cria nova transição. OS antigas não recebem tempos fictícios. Dashboards devem indicar a ausência de histórico.

Diagnóstico corresponde ao intervalo em `EM_DIAGNOSTICO`, execução a `EM_EXECUCAO` e finalização ao intervalo `FINALIZADA` até `ENTREGUE`. Para a média por status, somar intervalos fechados daquele status por OS e calcular a média entre as OS com intervalos fechados no recorte. Exibir separadamente intervalos ainda abertos e sua idade, sem tratá-los como concluídos. Consultas implementadas com janela UTC de 30 dias, fim no recorte e media por OS/status; ver os guias de métricas.

Volume diário usa criações confirmadas e datas de abertura persistidas, com fronteira diária em `America/Sao_Paulo`; duração por status usa o histórico persistido. Contadores de processo não são a única fonte para histórico diário, pois reinícios e réplicas alteram sua leitura. Latência, erros técnicos e recursos usam telemetria. Recusa de orçamento e CPF inválido não representam, por si, falha técnica de processamento de OS.

## Criterios originais do planejamento (etapa 1)

- Contrato HTTP/JWT, status do cliente e matriz de autorização definidos.
- Donos de rede, banco, schema, gateway e migrações definidos sem duplicação.
- Desenhos de componentes e sequência disponíveis.
- RFC e ADR distinguem o alvo do comportamento atual.
- Etapas futuras possuem critérios de aceite, sem depender de conta de nuvem nesta etapa.

A separacao local, os artefatos explicitos e a autenticacao/autorizacao foram implementados. Consultar a matriz de entrega para os proximos passos, especialmente ativacao do runner, publicacao dos repositorios e nuvem.
