# ADR 001 - Autenticação de cliente por CPF e autorização por recurso

Estado: decisao adotada na implementacao local de CPF/JWT, status e autorizacao. A implantacao serverless e a integracao em nuvem continuam pendentes; consultar a matriz de entrega.

## Contexto original antes da implementacao

O risco de subject administrativo sem usuario descrito neste contexto foi corrigido: o filtro atual exige usuario existente. A ADR preserva a motivacao original. Validacoes de RS256/JWKS, status e ownership estao implementadas localmente; Lambda/gateway AWS permanecem alvo.

No contexto original, o sistema autenticava administradores com usuário/senha, JWT HS256 e emissor `oficina-api`. O filtro anterior podia autenticar um subject sem usuário encontrado, apenas com autoridades vazias. Emitir outro JWT sem corrigir isso e sem restringir rotas permitiria acesso indevido a recursos.

## Decisão

Manter o login administrativo e criar `POST /api/v1/auth/clientes/token` na Function para CPF. O [OpenAPI](contratos/autenticacao.openapi.yaml) é a fonte dos formatos HTTP. Somente cliente existente e `ATIVO` recebe token. CPF é identificador de baixa garantia de identidade: este fluxo atende ao exercício acadêmico, mas não prova posse do documento. OTP/MFA não é adicionado a esta etapa.

JWT de cliente usa exclusivamente **RS256**, cabeçalho `typ=JWT`, `kid` obrigatório e estas claims obrigatórias:

| Claim | Contrato |
|---|---|
| `iss` | `urn:oficina:auth:local`, `urn:oficina:auth:homologacao` ou `urn:oficina:auth:producao`, conforme o único ambiente configurado |
| `aud` | String `oficina-api` |
| `sub` | `cliente:<id>` |
| `cliente_id` | ID positivo em string decimal, igual ao sufixo de `sub` |
| `role` | `CLIENTE` |
| `iat` | NumericDate UTC da emissão |
| `exp` | `iat + 900` segundos |
| `jti` | UUID gerado a cada emissão |

Tolerância máxima de relógio: 30 segundos. Rejeitar emissão no futuro além dessa tolerância, duração superior a 900 segundos, expiração, claims ausentes, audience/issuer incorretos e inconsistência entre IDs. Não emitir CPF, nome, e-mail ou chave de acompanhamento de OS no token. Sem refresh token: uma nova emissão usa novamente o endpoint CPF.

A Function possui a chave privada em segredo de runtime (gerenciador de segredos na nuvem; arquivo local ignorado/credencial de teste no laboratório). Publica somente chaves RSA públicas via `GET /.well-known/jwks.json`, com `kid`, `kty=RSA`, `use=sig`, `alg=RS256`, `n` e `e`. Nunca publicar `d`, `p`, `q` ou outro material privado.

A aplicação usa uma URI JWKS fixa da configuração do ambiente, nunca `jku`/`x5u` fornecidos no token. Cache de chaves públicas de até 5 minutos; `kid` desconhecido permite uma atualização controlada, limitada globalmente a uma tentativa por minuto por instância. Sem chave confiável, negar autenticação. Se uma chave já confiável está no cache válido, pode continuar sendo usada durante indisponibilidade do endpoint.

Rotação: publicar a nova chave antes de emitir com seu `kid`; aguardar o TTL do cache antes de iniciar a emissão e manter a chave pública antiga pelo menos por 15 minutos + 30 segundos após a última emissão antiga. Chaves de ambientes diferentes não são compartilhadas.

O validador administrativo continua separado: HS256, emissor `oficina-api`, segredo distinto por ambiente, usuário existente e perfil administrativo autorizado. Selecionar validadores apenas de uma lista configurada de emissor/algoritmo; ler `iss` não valida o token. Nunca usar uma chave pública RSA como segredo HMAC nem aceitar algoritmo escolhido livremente pelo token. Token de administrador desconhecido é rejeitado, não autenticado com autoridade vazia.

Depois da validação criptográfica, a aplicação consulta existência/status do cliente e aplica a [matriz de autorização](README.md#permissões-http-planejadas). Cliente inativo ou inexistente retorna 401 genérico; perfil válido sem permissão retorna 403; acesso a uma OS inexistente/de terceiro retorna 404. Falha do banco nessa verificação retorna 503. O gateway faz roteamento e limite de tráfego; a aplicação não confia em cabeçalhos de identidade enviados pelo cliente.

## Limites de exposição

Limite inicial do endpoint CPF: alvo agregado de 10 chamadas por segundo por rota, com burst de 20, configurável no gateway e resposta 429. O throttling é melhor esforço e não representa cota exata nem limite por IP. Configurar o equivalente no Traefik local e no API Gateway HTTP; não pressupor controle por IP nativo no gateway de nuvem. A resposta 429 pode usar o corpo nativo do gateway; consumidores usam o status HTTP, sem depender de um envelope específico ou de Retry-After. Não usar CPF bruto como chave de log/label. A Function usa timeout de 5 segundos para consulta ao banco e encerra com 503 em falha/dependência indisponível; não emite token como fallback.

Logs de autenticação registram categoria de resultado e correlação, nunca CPF, senha, JWT ou resposta SQL. Cliente inexistente e inativo produzem o mesmo 401 externo. As APIs públicas já protegidas por chave de OS mantêm essa validação durante a transição.

## Consequências e aceite da implementação

- A aplicação precisa de validação RSA/JWKS e regras de autorização adicionais; não remover HS256 administrativo nesta migração.
- Cadastro precisa de status, migração e interface SQL v1 antes da Function.
- Testar CPF válido/inválido, normalização, inexistente/inativo, banco indisponível, assinatura inválida, algoritmo trocado, audience/issuer/ID inconsistentes, expiração, rotação e acesso a recurso de terceiro.
- Preservar abertura/decisão de orçamento/estoque e o login administrativo; reusar os testes existentes.
- Validar localmente primeiro. Em homologação validar também IAM, conexão privada da Function, JWKS e gateway reais.
