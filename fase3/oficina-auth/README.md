# Oficina Auth

[Metricas privadas, logs seguros e traces OTLP](docs/observabilidade.md).

[Execucao integrada no Kubernetes local](docs/kubernetes-local.md).

[CI/CD e entrega de releases validadas ao Kubernetes local](docs/ci-cd-local.md).

Function Java 21 de autenticacao por CPF, com nucleo compartilhado pelo HTTP local e pelo adaptador AWS Lambda/API Gateway HTTP v2. Consulta existencia/status em PostgreSQL e emite JWT RS256 somente para cliente ATIVO. Publica JWKS exclusivamente publico. A API principal integra esse JWT na etapa 5 local, com autorizacao por cliente e recurso. Deploy em nuvem continua em etapa posterior.

## Contratos e arquitetura

- [OpenAPI](docs/fase3/contratos/autenticacao.openapi.yaml).
- [ADR de JWT e rotacao](docs/fase3/adr-001-autenticacao.md).
- [Arquitetura integrada](docs/fase3/README.md).
- [Diagrama deste projeto](docs/arquitetura-auth.mmd).

Domain valida CPF; application decide autenticacao; adapters/postgres consulta a view; security assina/publica chaves; adapters/http executa localmente; adapters/lambda adapta o evento. Nao depende de caminhos de outros repositorios.

| Endpoint | Resultado |
|---|---|
| POST /api/v1/auth/clientes/token com `{"cpf":"52998224725"}` | access_token, token_type Bearer, expires_in 900, cliente_id |
| GET /.well-known/jwks.json | Somente chaves RSA publicas; cache de cinco minutos; nao consulta banco |

CPF aceita onze digitos ou mascara, com espacos externos e ate 32 caracteres originais. Valida digitos verificadores e rejeita letras, repeticao e CNPJ. JSON permite somente cpf string; duplicados, campos extras, trailing tokens, tipo diferente de application/json e corpo acima de 4096 bytes retornam 400. Inexistente/INATIVO compartilham 401 generico; dependencia/assinatura indisponivel retorna 503 sem token. Tokens/erros usam no-store e nao ecoam CPF, senha ou excecoes. Rotas/metodos desconhecidos retornam 404/405.

O gateway local da etapa 5 aplica limite agregado ao POST de CPF: media 10 chamadas/segundo, burst 20, melhor esforco por instancia. Ele sobrescreve a chave de agrupamento antes do limiter; mudar Host, IP ou header nao cria outro bucket. JWKS permanece fora desse limiter. A resposta 429 e nativa do gateway, sem garantia de envelope JSON ou Retry-After. O HTTP direto da Function nao implementa throttling e nao deve ser exposto publicamente.

## Build e CI

Requisitos: Java 21, Python 3.12 para OpenAPI e Docker para o laboratorio. Windows usa mvnw.cmd; Linux/macOS usa ./mvnw.

```powershell
./mvnw.cmd -B verify
python -m pip install -r requirements-ci.txt
python scripts/check_openapi.py
```

Artefato: target/oficina-auth.jar, com dependencias e main HTTP local. CI valida contrato, executa testes e publica release somente depois de conferir imagem Docker, SHA256 e origem Git. O CD local depende de opt-in `LOCAL_CD_ENABLED`, runner Windows confiavel e configuracao privada explicita; PR nunca faz deploy. Esses requisitos remotos nao sao anunciados como ja configurados. Nao faz deploy cloud nesta etapa. O contexto Docker inclui somente o JAR; configuracoes e chaves ficam fora da imagem. [Fluxo, configuracao e validacao sem deploy](docs/ci-cd-local.md).

## Laboratorio com PostgreSQL real

Aplicar primeiro a V003 fornecida pela API. A view public.auth_clientes_v1 deve ter apenas cliente_id/cpf/status. Usar leitor dedicado, nunca a credencial administrativa ou da aplicacao.

O operador prepara a credencial no projeto Infra Banco, usando scripts/configure_local_auth_reader.py com container/rede/saida explicitos. O bootstrap verifica o laboratorio, cria usuario novo com SELECT somente na view e recusa sobrescrever arquivo/role. O Auth recebe esse arquivo como input; nao procura arquivos vizinhos automaticamente.

```powershell
# Definir JAVA_HOME para Java 21 e executar verify antes.
python scripts/prepare_local.py --database-config C:/privado/database-reader.env --network oficina-fase3-local_default
docker compose up --build -d
```

O script gera chaves RSA em .generated/keys e configuracao .generated/auth.env, sem imprimir segredos. Recusa sobrescrever arquivos existentes. Compose publica somente 127.0.0.1:18090, usa a rede escolhida e monta as chaves read-only em runtime. .env guarda apenas rede/porta. Para outro laboratorio simultaneo, usar projeto Compose distinto com -p e outra AUTH_PORT.

No Linux, o preparo tambem grava AUTH_UID/AUTH_GID do usuario host e o Compose executa com essa identidade, para ler a privada 0600 sem abrir permissao a outros usuarios. No Windows, usa 1001 e a privada/configuracao recebem ACL do proprietario. O laboratorio real desta etapa foi validado em Windows/Docker Desktop; o CI valida build e testes Java em Linux, sem afirmar um deploy cloud ou teste de bind mount Linux realizado.

```powershell
curl.exe http://127.0.0.1:18090/.well-known/jwks.json
docker compose logs --tail 20 auth
docker compose down
```

Enviar CPF de cliente ATIVO no banco de teste para solicitar token. Nao registrar a resposta. A API principal continua em seu proprio projeto/porta e aceita o JWT de cliente quando CLIENT_AUTH_ENABLED esta habilitado. Confere assinatura, issuer/audience, status atual do cliente e propriedade do recurso; o token de cliente nao concede permissoes administrativas.

## Entrada integrada pelo gateway local

O gateway pertence a oficina-infra-kubernetes e usa a rede Docker externa escolhida explicitamente. Seus arquivos e instrucoes ficam em `local/gateway` naquele projeto; este repositorio nao le configuracoes de repositorios vizinhos. Preparar API e Auth na mesma rede com aliases `api` e `auth` antes de iniciar o gateway.

| Entrada | Endereco local | Responsabilidade |
|---|---|---|
| Gateway | `http://127.0.0.1:18091` | POST exato de token e GET exato de JWKS para Auth; demais rotas declaradas para API |
| Auth direto | `http://127.0.0.1:18090` | Diagnostico local do contrato, sem rate limit |
| API direta | `http://127.0.0.1:18089` | Aplicacao e healthchecks do laboratorio |

O cliente solicita token no gateway e o usa em `Authorization: Bearer <token>` para acessar a API pelo mesmo gateway. Nao colocar JWT em URL, logs ou arquivos versionados. A API consulta JWKS pela URI interna fixa `http://auth:8080/.well-known/jwks.json`, nao por enderecos enviados no token. Cabecalhos auxiliares de cliente/perfil nao substituem a validacao criptografica ou a autorizacao.

O gateway nao publica `/actuator`, dashboard ou Docker socket. HTTP e apenas loopback, sem TLS para o laboratorio. Homologacao/producao precisam das configuracoes de nuvem e TLS correspondentes; a execucao local nao comprova esses ambientes.

## Configuracao e rotacao

Variaveis: JDBC_DATABASE_URL, DB_USERNAME, DB_PASSWORD **ou** DB_PASSWORD_FILE, AUTH_PRIVATE_KEY_FILE (PKCS8 PEM/DER), AUTH_PUBLIC_KEY_FILE (X509 PEM/DER), AUTH_KID e AUTH_ISSUER. Nao fornecer ambas as formas de senha. Emissor permitido: urn:oficina:auth:local, urn:oficina:auth:homologacao ou urn:oficina:auth:producao. Cada ambiente possui chaves e credenciais separadas.

O par deve corresponder e ter pelo menos 2048 bits. A privada e carregada de arquivo de runtime, nunca gerada no startup. Em nuvem, preparar o arquivo por bootstrap de segredo confiavel; O adaptador Lambda agora aceita AUTH_SECRET_ARN para bootstrap Secrets Manager em memoria; ver [Terraform e runtime cloud](cloud/function/README.md). HTTP local continua usando arquivos/env. Provisionamento e CD cloud continuam pendentes. JDBC usa consulta parametrizada e timeouts de conexao/socket/query de cinco segundos, sem pool. Configurar concorrencia e timeout da Lambda na implantacao real.

AUTH_ADDITIONAL_JWKS_FILE opcional: JSON `{"keys":[...]}` com ate quatro chaves adicionais estritamente publicas, com kids unicos. JWKS publica atual/adicionais; somente a privada atual assina. Rejeita campos privados/extras, RSA curta, algoritmo incorreto e kids repetidos. Para rotacao: publicar nova publica antes de assinar com ela, aguardar cache de cinco minutos e manter publica antiga por pelo menos 15 minutos + 30 segundos apos ultima emissao antiga. Alterar configuracoes exige reinicio/redeploy; nao ha rotacao automatica pelo script local.

## Adaptador Lambda preparado

Handler: br.com.fiap.auth.adapters.lambda.LambdaHandler::handleRequest. Artefato target/oficina-auth.jar; runtime java21; API Gateway payloadFormatVersion 2.0. Recebe Map de evento, aceita body base64 e devolve statusCode/headers/body/isBase64Encoded. A assinatura POJO segue o [runtime Java da AWS](https://docs.aws.amazon.com/lambda/latest/dg/java-handler.html); o envelope segue a [integracao HTTP API v2](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-lambda.html).

Os testes locais verificam o envelope e o nucleo. Validacao real de IAM, rede privada, cold start e execucao no servico AWS pertence a homologacao/producao. Nenhum deploy cloud e anunciado nesta etapa.

## Dados e telemetria

Nao versionar .generated, .env reais, privadas, credenciais ou tokens. A Function nao registra corpos, CPF, JWT, senhas ou excecoes SQL; startup local registra apenas evento fixo. CPF sozinho identifica, mas nao prova posse do documento: esse e o fluxo academico definido na ADR. A Auth HTTP possui metricas privadas, logs JSON e spans reais SERVER/DB CLIENT: ver [observabilidade](docs/observabilidade.md). O adaptador Lambda nao inicia esses listeners locais; instrumentacao e deploy cloud continuam pendentes.

## Auth Lambda preparada em Terraform

[cloud/function](cloud/function/README.md) define Java 21, rede privada aprovada, IAM restrito, versao publicada e alias live. O runtime carrega chaves/credencial de Secrets Manager em memoria, com cache limitado, issuer por ambiente e JDBC verify-full; nenhum valor de segredo vai para Terraform/env. Suite Java atual: 69 testes aprovados. Esta preparacao nao comprova deploy AWS ou smoke remoto.

## CD Terraform cloud preparado

[Contrato de ativacao](docs/cloud-terraform-cd.md): workflow independente, OIDC por stack/ambiente, backend S3 protegido e apply do plano salvo com bloqueio de exclusoes/substituicoes. Auth usa apenas seu release testado do mesmo SHA. Acesso, roles, estado inicial e execucao reais continuam pendentes.
