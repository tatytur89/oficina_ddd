# Observabilidade da Auth HTTP

O servidor HTTP local instrumenta a Auth sem mudar o contrato CPF/JWT. O adaptador Lambda continua separado e nao inicializa listeners locais. As metricas nao sao publicadas pelo handler de negocio na porta 8080.

| Variavel | Padrao e uso |
|---|---|
| AUTH_METRICS_BIND | 127.0.0.1; usar 0.0.0.0 apenas no Pod com Service interno |
| AUTH_METRICS_PORT | 9091; deve diferir de AUTH_HTTP_PORT |
| AUTH_OTLP_TRACES_ENDPOINT | vazio desabilita exportacao; HTTP/protobuf com caminho /v1/traces, por exemplo http://otel-collector.oficina-observability-fase3.svc.cluster.local:4318/v1/traces |
| LOGGING_FILE_NAME | vazio grava JSON em stdout; opcional arquivo UTF-8 append em diretorio previamente criado e gravavel pelo usuario sem root |

GET /metrics existe somente no listener privado. Counters auth_http_requests_total e summary count/sum auth_http_request_duration_seconds usam apenas labels finitos route=token/jwks/outros, method=GET/POST/OUTROS e outcome=sucesso/recusa/falha_tecnica. Respostas 4xx sao recusas, 5xx falhas tecnicas. As metricas auth_db_lookup_duration_seconds_count/sum, auth_db_lookup_errors_total e auth_uptime_seconds nao possuem labels com dados do cliente. Counters e uptime reiniciam com o processo. A latencia HTTP mede processamento do handler, sem incluir envio completo do corpo pela rede.

Logs possuem timestamp, service.name, evento, rota classificada, metodo limitado, status, resultado, duracao, correlation_id, trace_id e span_id. Nunca incluem CPF, JWT, senha, SQL, corpo, query string, caminho arbitrario ou valores de headers. X-Correlation-ID aceita UUID completo; outros valores sao substituidos. Traceparent W3C versao 00 valido e nao nulo estabelece pai do span; headers arbitrarios e baggage nao sao propagados.

O SDK OpenTelemetry real cria span SERVER para a requisicao e CLIENT para consulta ao banco, contendo apenas operacao SELECT e identificacao PostgreSQL. Falhas marcam ERROR sem registrar excecao ou sua mensagem. A exportacao OTLP usa fila limitada, timeout de dois segundos e batch; perda de telemetria em indisponibilidade nao bloqueia autenticacao. Porta privada, Service interno e autorizacao do coletor devem ser configurados pelo ambiente. Nao expor metricas no gateway publico.

Dependencias fixadas em OpenTelemetry Java 1.69.0 conforme [documentacao do SDK](https://opentelemetry.io/docs/languages/java/sdk/) e [repositorio oficial](https://github.com/open-telemetry/opentelemetry-java). Sem endpoint OTLP o SDK ainda gera IDs reais de spans para os logs, mas nao envia traces para backend.
