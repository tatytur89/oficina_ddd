# RFC 001 - Integração da Fase 3 e divisão dos projetos

Estado: arquitetura selecionada e implementada incrementalmente no laboratorio local. As partes AWS sao arquitetura alvo ainda nao provisionada. Consultar a matriz de entrega para o estado atual.

## Problema no inicio do planejamento

O repositório atual reúne aplicação, kind, rede/EKS/RDS e scripts com caminhos relativos. O login é administrativo. A Fase 3 exige quatro repos, autenticação serverless por CPF, deploy automático em nuvem e observabilidade.

## Proposta

Adotar a [divisão de responsabilidades](README.md#quatro-projetos-e-propriedade-dos-recursos) e o [contrato de autenticação](contratos/autenticacao.openapi.yaml). Reaproveitar o núcleo Hexagonal e os fluxos de OS. Criar apenas a Function separada necessária à autenticação, sem decompor o restante em microsserviços.

Infra Kubernetes possui a rede; Banco consome seus outputs e concede acesso técnico; aplicação aplica o schema versionado. Function consulta a interface SQL estável `auth_clientes_v1`, com privilégio de leitura. O gateway pertence à infra Kubernetes e suas rotas são aplicadas após existirem a Function e a API. Manter estados distintos de plataforma e entrada para não criar dependência circular.

AWS é o alvo inicial, reaproveitando EKS/RDS: Lambda e API Gateway HTTP completam a arquitetura. A escolha pode ser revista por RFC se acesso/custo inviabilizarem a demonstração, preservando os contratos. Não provisionar recursos nesta etapa.

## Alternativas e consequências

- Manter um único repositório: simplifica desenvolvimento, mas não atende à organização exigida.
- Fazer a Function chamar uma API interna para consultar CPF: evita consulta SQL direta, mas adiciona dependência de disponibilidade da aplicação ao login. Escolhida interface SQL de leitura com versão explícita.
- Criar vários serviços de negócio: aumenta o trabalho sem exigência correspondente. Preservar o serviço atual.
- Manter somente kind na entrega: útil para testes, insuficiente para o deploy automático em nuvem da Fase 3.
- Tornar Vault obrigatório nos quatro CIs: cria dependência de unseal manual e não é exigido. Preservar seu uso local opcional.

## Implantação incremental

1. Preparar quatro projetos e CI inicial; manter execução integrada local.
2. Migrar status do cliente e interface SQL de autenticação, preservando dados.
3. Implementar Function, JWT e autorização; integrar Traefik local.
4. Validar os fluxos existentes e identidade de cliente em PostgreSQL real.
5. Registrar histórico de status; instrumentar logs/métricas/traces e dashboards.
6. Consolidar CI; adaptar Terraform e automatizar homologação, depois produção.

Antes de separar estados já aplicados, inventariar recursos. Usar migração/importação controlada; não executar destroy/recreate para reorganizar diretórios. Alterações aditivas de schema precedem os consumidores. Não remover a interface SQL v1 enquanto houver Function em produção usando-a.

## Validação e documentação

Reaproveitar testes de domínio/arquitetura, fluxo de OS, concorrência e smoke isolado. Adicionar testes de contrato, identidade/perfil e acesso a recurso de terceiro. CI confirma schema em PostgreSQL e builds por SHA. Testes locais não comprovam IAM, rede, Lambda ou RDS; esses contratos recebem smoke real em homologação.

Cada projeto terá README e diagrama próprios; esta documentação fornece a visão integrada inicial. Evoluir ER, RFCs e ADRs junto das implementações. Vídeo/PDF e links externos só serão preenchidos com evidências reais.

## Estado consolidado

A implementacao local inclui Auth/JWT, gateway, historico transacional, observabilidade Kubernetes e entrega local de alertas. Fontes Terraform serverless/entrada AWS foram preparadas e testadas offline; sua implantacao real, os quatro repositorios remotos e homologacao/producao continuam pendentes. Ver [arquitetura atual](../../../ARQUITETURA-ATUAL.md); os passos incrementais acima preservam a ordem original, nao uma lista de funcionalidades ainda ausentes.
