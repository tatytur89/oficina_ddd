# Gateway local da Fase 3

Traefik v3.7.16 fixado por digest, com configuracao via arquivo. Integra os servicos locais `api` e `auth` sem ler arquivos de outro repositorio, sem Docker socket, dashboard, descoberta automatica ou credenciais. O gateway pertence a infraestrutura Kubernetes, embora este adaptador de laboratorio seja iniciado pelo Compose para validar os contratos antes do deploy em nuvem.

HTTP e publicado **somente em 127.0.0.1:18091**. Nao ha TLS neste laboratorio; nao expor esta porta na rede/internet. API Gateway gerenciado, TLS, rede privada na nuvem e observabilidade completa continuam em etapas posteriores. [Diagrama especifico](arquitetura.mmd).

## Rede e inicializacao

Preparar API/PostgreSQL e Function conforme os READMEs dos respectivos projetos. Ambos precisam estar na mesma rede Docker, com aliases `api` e `auth`. Esta configuracao nao cria nem altera essa rede, o banco, volumes ou segredos. O operador informa o nome da rede verificada em `.env`; ela nao e inferida de caminhos vizinhos.

Na pasta `local/gateway`:

```powershell
Copy-Item .env.example .env
# Editar DATABASE_NETWORK com o nome exato da rede existente.
docker compose config --quiet
docker compose up -d
```

Nunca sobrescrever um `.env` configurado. `GATEWAY_PORT` permite outra porta loopback; outro laboratorio simultaneo exige tambem projeto Compose distinto com `-p`. A imagem nao precisa de build. O provider e montado read-only; o container executa sem root, com filesystem read-only e capacidades removidas.

O operador tambem configura a API para aceitar JWT de cliente e uma URI JWKS fixa `http://auth:8080/.well-known/jwks.json`, conforme o contrato de autenticacao. O gateway encaminha o header Authorization, mas nao autentica por CPF/clienteId/role enviados em headers auxiliares. A aplicacao deve validar assinatura, emissor, audience, status do cliente e propriedade do recurso. Expor o gateway nao substitui essa validacao.

## Rotas publicadas

| Metodo/caminho | Destino | Controle |
|---|---|---|
| POST `/api/v1/auth/clientes/token` | Function `auth:8080` | Chave constante e limite compartilhado |
| GET `/.well-known/jwks.json` | Function `auth:8080` | Sem limiter de CPF |
| `/api/v1` e seus subcaminhos, exceto o endpoint de token | API `api:8080` | Seguranca aplicada pela API |
| `/swagger-ui`, `/swagger-ui.html`, `/swagger-ui/…`, `/v3/api-docs` e subcaminhos | API | Documentacao |
| `/acompanhamento` e subcaminhos | API | Chave propria da OS conforme regras existentes |
| `/actuator` e subcaminhos | Sem rota | 404 do gateway |

Rotas exatas de autenticacao tem prioridade sobre a regra da aplicacao. Metodos diferentes dos declarados para token/JWKS nao ganham fallback para outra API. Nao existe rota catch-all `/`; healthchecks continuam internos. A configuracao de rotas nao concede permissoes de negocio.

## Limite de trafego local

Apenas o POST de CPF usa um token bucket de **media 10 requisicoes/segundo, periodo 1s e burst 20**. O middleware de headers sobrescreve `X-Oficina-Rate-Key` com a constante `cpf-login` **antes** do rate limiter. Este agrupa pelo valor constante; mudar IP, Host, X-Forwarded-For ou enviar outro valor desse header nao cria outro bucket. O header nao carrega identidade nem autoriza acesso.

O bucket e compartilhado por todas as chamadas dessa rota **nesta unica instancia**. Nao e limite por CPF/IP, nem quota distribuida entre replicas. Uma rajada pode consumir ate 20 tokens imediatamente, enquanto o bucket e reposto na taxa configurada. Excesso recebe 429 do Traefik e nao chega a Function; o corpo/headers desse erro sao os nativos do proxy nesta etapa, sem garantia de envelope JSON da Function. JWKS permanece acessivel durante a limitacao do login.

Esses parametros sao os do laboratorio da etapa 5. Politica final por ambiente e o contrato HTTP compartilhado devem refletir a configuracao efetivamente adotada; o exemplo anterior de 10/minuto por IP nao descreve este limite global local. A versao de nuvem precisara definir seu mecanismo real e nao pode tratar varios buckets independentes como quota global.

Referencias oficiais: [RateLimit e criterios de agrupamento](https://doc.traefik.io/traefik/reference/routing-configuration/http/middlewares/ratelimit/), [middleware Headers](https://doc.traefik.io/traefik/reference/routing-configuration/http/middlewares/headers/) e [regras/prioridades dos routers](https://doc.traefik.io/traefik/reference/routing-configuration/http/routing/rules-and-priority/).

## Verificacoes

Validacao estatica, sem Docker, servicos ou segredos:

```powershell
python -m pip install -r requirements-check.txt
python check_gateway.py
```

O CI deste repositorio executa a verificacao estatica junto das validacoes Terraform. Esse check nao comprova que a rede/servicos existem ou que JWT e autorizado; o teste de integracao executavel precisa validar separadamente:

- JWKS e versao da API pelo gateway.
- Cliente ativo autentica e abre apenas OS propria; recursos de terceiros sao negados pela API.
- Rotas administrativas nao aceitam token de cliente nem headers de identidade forjados.
- `/actuator/health` nao e publicado.
- Rajada de login produz 429, inclusive com IP/Host/chave de agrupamento forjados, enquanto JWKS continua respondendo.

Os logs operacionais sao JSON, nivel INFO, sem access log. Nao registrar CPF, JWT ou senhas em console compartilhado durante os testes. Derrubar o gateway com `docker compose down` remove apenas seu container/rede Compose propria, preservando a rede externa e os bancos dos demais projetos.
