# Autenticacao e autorizacao de clientes - etapa 5 local

A Function do projeto oficina-auth emite JWT de cliente por CPF. A API valida esse token, confirma o status atual do cliente e limita as operacoes ao perfil e aos recursos do proprio cliente. O gateway local do projeto Infra Kubernetes integra os dois servicos em loopback. Esta implementacao nao representa deploy em nuvem.

## Identidades separadas

- Administrador: login atual `POST /api/v1/auth/login`, JWT HS256 com emissor `oficina-api`; o usuario precisa existir e possuir autoridade administrativa para rotas ADMIN.
- Cliente: `POST /api/v1/auth/clientes/token` na Function, JWT RS256 com emissor do ambiente, `aud=oficina-api`, `sub=cliente:<id>`, `cliente_id` correspondente e `role=CLIENTE`. Validade de 900 segundos; sem refresh token.

O CPF e validado pela Function, que consulta a view `public.auth_clientes_v1` com um leitor restrito. CPF sozinho nao comprova posse do documento; este e o fluxo academico definido na ADR. A API nao aceita CPF, ID ou role de headers auxiliares como identidade, nem transforma JWT de cliente em permissao administrativa.

## Configuracao da API

| Variavel | Uso |
|---|---|
| `CLIENT_AUTH_ENABLED` | Habilita o validador de cliente; default fora do Compose e false. |
| `CLIENT_AUTH_ISSUER` | Um unico emissor configurado: `urn:oficina:auth:local`, `urn:oficina:auth:homologacao` ou `urn:oficina:auth:producao`. |
| `CLIENT_AUTH_JWKS_URI` | URI fixa e confiavel das chaves publicas; obrigatoria quando habilitado. |

No Compose desta API o default e `CLIENT_AUTH_ENABLED=true`, emissor local e JWKS `http://auth:8080/.well-known/jwks.json`. A Function precisa compartilhar a rede Docker e o alias `auth`; nenhum arquivo de oficina-auth e lido pela API. O leitor de banco da Function nao substitui as credenciais proprias da aplicacao.

Para testar apenas os fluxos administrativos, definir `CLIENT_AUTH_ENABLED=false` no ambiente/arquivo local e recriar o servico API. Iniciar a API nao busca JWKS imediatamente; o acesso de cliente e que exige uma chave confiavel. O administrador continua independente da disponibilidade da Function, mas continua precisando do banco da aplicacao.

URI JWKS em homologacao/producao exige HTTPS; HTTP e aceito apenas para o emissor local e hosts de laboratorio explicitamente permitidos pelo validador. Redirecionamentos nao sao seguidos. Nunca fornecer URI por `jku`, `x5u` ou outro campo do JWT.

## Fluxo pelo gateway

1. Preparar PostgreSQL e aplicar V003 antes do novo binario, conforme [modelo de clientes](modelo-clientes.md).
2. Preparar e iniciar oficina-auth com usuario restrito, chaves de runtime e a rede externa escolhida pelo operador.
3. Iniciar/recriar a API com a configuracao de cliente habilitada.
4. Iniciar o gateway `local/gateway` do projeto Infra Kubernetes na mesma rede, sem acesso a Docker socket ou credenciais da aplicacao.
5. Solicitar token por `POST http://127.0.0.1:18091/api/v1/auth/clientes/token` com CPF de cliente ATIVO do laboratorio.
6. Usar `Authorization: Bearer <token>` nas operacoes permitidas da API pelo mesmo gateway. Nao guardar o token em URL, logs ou arquivo versionado.

As portas diretas 18089 (API) e 18090 (Auth) permanecem para diagnostico local, em loopback. O gateway usa 18091, publica apenas rotas declaradas e deixa `/actuator` sem rota. Os healthchecks da API continuam locais/internos; HTTP loopback nao substitui TLS em nuvem.

## Matriz de permissoes

| Operacao | Cliente autenticado |
|---|---|
| `POST /api/v1/ordens-servico` | `clienteId` precisa corresponder ao JWT e o veiculo pertencer ao mesmo cliente. |
| `GET /api/v1/ordens-servico/{id}` | Somente OS propria; inexistente e terceiro compartilham 404. |
| `GET /api/v1/ordens-servico/cliente/{clienteId}` | Somente o proprio ID; outro ID retorna 403. |
| `GET /api/v1/veiculos/cliente/{clienteId}` | Somente o proprio ID; outro ID retorna 403. |
| `GET /api/v1/servicos` e `GET /api/v1/servicos/{id}` | Permitidos para consultar o catalogo de servicos. |
| Fila geral, consultas globais, estoque/pecas, diagnostico, orcamento, transicoes, exclusao manual e demais CRUDs | Exigem ADMIN; cliente recebe 403. |

A abertura preserva o corpo atual e resolve precos/itens no servidor. `clienteId` de terceiro retorna 403; veiculo inexistente/de terceiro retorna 404; corpo ou identificadores invalidos continuam sujeitos a validacao 400. Nenhuma dessas recusas cria OS ou baixa estoque.

Acompanhamento, decisao externa de orcamento e avaliacao que ja usavam a chave da OS continuam exigindo essa chave e, quando aplicavel, versao do orcamento. As rotas publicas existentes nao tornam a fila ou outras operacoes administrativas publicas.

## Validacao e falhas

O JWT de cliente precisa de assinatura RS256, `typ=JWT`, `kid`, emissor/audience corretos, ID positivo consistente entre `sub` e `cliente_id`, perfil CLIENTE, `iat`, `exp` e `jti` UUID. Tokens expirados, assinaturas invalidas, algoritmos diferentes e headers extras de chave/algoritmo sao rejeitados. O validador aplica tolerancia maxima de relogio de 30 segundos e duracao maxima de 900 segundos.

Chaves publicas sao obtidas somente da URI configurada e mantidas em cache por ate cinco minutos. Uma atualizacao por `kid` desconhecido e controlada por cooldown global de um minuto por instancia. JWKS invalido ou indisponivel nao fornece confianca; sem chave valida, a API retorna erro em vez de aceitar o token. Chave conhecida em cache ainda valido pode ser usada durante indisponibilidade do JWKS; cliente/status continuam sendo verificados no banco a cada requisicao de cliente.

| Situacao | Resultado |
|---|---|
| Bearer invalido, expirado, identidade ausente ou cliente INATIVO/inexistente | 401 generico. |
| Perfil sem permissao ou clienteId de terceiro no corpo/lista | 403. |
| OS ou veiculo individual inexistente/de terceiro | 404 sem revelar o proprietario. |
| Falha na consulta de cliente/proprietario ou indisponibilidade do JWKS sem cache confiavel utilizavel | 503 generico; nenhum acesso por fallback. |
| Excesso de POSTs de CPF pelo gateway | 429 nativo do gateway. |

Inativacao bloqueia novas requisicoes de cliente mesmo com token ainda nao expirado; nao desfaz operacoes ja confirmadas. Token de administrador cujo usuario nao existe nao e autenticado com autoridades vazias. Nao imprimir token, CPF, senha ou detalhes de JDBC/JWKS ao diagnosticar erros.

O limiter do gateway local e agregado por rota/instancia: alvo de 10 requisicoes por segundo, burst 20 e melhor esforco. O gateway sobrescreve sua chave interna de agrupamento antes do limiter. Nao e quota por CPF/IP nem controle distribuido entre replicas. JWKS fica fora desse limiter; os clientes nao devem depender de envelope JSON ou Retry-After no 429.

## Verificacao e limites da etapa

Reusar os testes de abertura, orcamento e estoque junto de JWT/ownership. Os cenarios relevantes incluem assinatura/claims invalidas, usuario administrativo removido, cache/rotacao JWKS, cliente inativo, recurso de terceiro e headers de identidade forjados. Validar a entrada direta e pelo gateway; login bem-sucedido sozinho nao comprova autorizacao de recursos.

O CD dos quatro projetos, API Gateway/Lambda/RDS gerenciados, conectividade privada, IAM e TLS dependem de validacao real em homologacao. Logs/traces/metricas completos e dashboards pertencem a etapa de observabilidade. Cancelamento e exclusao manual de OS continuam fora desta mudanca de identidade.
