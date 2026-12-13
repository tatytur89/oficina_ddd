# Observabilidade local - etapa 7

Stack de laboratorio para a API: Prometheus, Grafana, Tempo, Loki e OpenTelemetry Collector. As imagens estao fixadas por versao e digest; os endpoints publicados ficam somente em `127.0.0.1`. Nao ha Docker socket, coleta ampla de containers, credenciais de banco, dependencia de Vault ou provisionamento de nuvem. [Diagrama](arquitetura.mmd).

## Preparar os inputs explicitos

Requisitos: Docker Linux, Compose v2, Python 3.12 e memoria disponivel para os cinco servicos. A rede deve existir e conter a API pelo alias `api`. O volume de logs e externo e pertence a API; esta stack monta somente sua leitura no collector. Nenhum caminho de repositorio vizinho e descoberto automaticamente.

No projeto oficina-api, aplicar V004 e iniciar a imagem atual com o overlay de observabilidade:

```powershell
./mvnw.cmd -B verify -Ddependency-check.skip=true
python scripts/package_migrations.py
docker compose run --rm migrations
docker compose -f docker-compose.yaml -f docker-compose.observability.yaml up --build -d
```

O overlay da API inicializa `oficina-fase3-logs` e o arquivo `/var/log/oficina/api.json`, com escrita pela API. Management/Prometheus usa `api:9090/actuator/prometheus` somente na rede Docker, sem publicar a porta 9090 no host ou no gateway. A API envia traces para `http://otel-collector:4318/v1/traces`. A inicializacao da API pode anteceder o collector; aguardar ambos antes de verificar ingestao.

Nesta pasta `local/observability`, informar a rede verificada pelo operador:

```powershell
python prepare_local.py --network oficina-fase3-local_default --log-volume oficina-fase3-logs
docker compose config --quiet
docker compose up -d
```

O nome acima e exemplo do laboratorio padrao. O script gera `.env` uma unica vez, com senha administrativa Grafana aleatoria, sem imprimir valores e sem alterar Docker. No POSIX usa 0600; no Windows restringe ACL ao usuario antes de gravar a senha. Arquivo existente e recusado. Nunca sobrescrever uma configuracao pronta nem copiar `.env` para Git.

`storage-init` usa root somente para preparar os cinco volumes de dados proprios, sem rede. Os servicos permanentes usam UIDs sem root. Configuracoes/provisionamento sao montados read-only; o collector le apenas o arquivo JSON declarado, mantendo offsets no seu volume. As portas abaixo precisam estar livres; para outro laboratorio simultaneo, escolher portas e projeto Compose distintos antes de iniciar.

| Servico | Endereco do host | Uso |
|---|---|---|
| Grafana | `http://127.0.0.1:18092` | Viewer anonimo local; painel e Explore |
| Prometheus | `http://127.0.0.1:19090` | Queries, targets e alertas |
| Tempo | `http://127.0.0.1:13200` | Busca e leitura de traces |
| Loki | `http://127.0.0.1:13100` | Queries de logs |
| Collector OTLP | `127.0.0.1:14317` / `http://127.0.0.1:14318` | Entrada gRPC/HTTP de teste no host; API usa alias interno |

Grafana permite somente Viewer anonimo; o login administrativo usa uma credencial privada gerada. Os backends locais nao possuem autenticacao/TLS e nao devem ser expostos a rede/internet. Os volumes possuem dados do laboratorio; nao montar logs de aplicacoes alheias ou com dados reais sem uma politica de tratamento adequada.

## Painel e significado das metricas

Abrir [Oficina - operacao local](http://127.0.0.1:18092/d/oficina-operacao-local). O UID `oficina-operacao-local` e fixo, e os datasources provisionados tem UIDs `prometheus`, `loki` e `tempo`. Painel/provisionamento estao versionados, sem depender de importacao manual pela interface.

O dashboard possui 18 paineis. `SQL das metricas` verifica se as consultas dos agregados de negocio estao disponiveis. Valor 0 significa falha de consulta: os outros gauges podem manter o ultimo snapshot conhecido, mesmo com o scrape/processo disponivel. Nao interpretar esses valores em cache como dados atuais; em multiplas replicas, o minimo dessa disponibilidade destaca qualquer instancia com consulta falhando.

| Indicador | Fonte e criterio |
|---|---|
| Disponibilidade | `up{job="oficina-api"}` indica sucesso do scrape; nao substitui healthcheck funcional ou monitor externo. |
| Consulta SQL das metricas | `oficina_observabilidade_consulta_sucesso`; 0 sinaliza dados de negocio potencialmente antigos, independentemente do sucesso do scrape. |
| Uptime, CPU e memoria | `process_uptime_seconds`, `process_cpu_usage` e `jvm_memory_used_bytes`, do processo/JVM local. |
| Latencia HTTP | Taxas de `http_server_requests_seconds_sum/count`; media ponderada, sem anunciar p95 inexistente. |
| OS criadas no dia | Gauge SQL `oficina_os_criadas_dia`; fronteira diaria em America/Sao_Paulo; usar max, nunca somar a mesma contagem global entre replicas. |
| Duracao por status | `oficina_os_tempo_status_os_seconds`: media entre OS da soma dos intervalos fechados conhecidos por OS/status no recorte UTC. Usar max entre replicas, nunca sum. |
| Amostra e janela | `oficina_os_tempo_status_os_amostras` conta OS distintas por status; `oficina_os_tempo_status_janela_dias` mostra janela movel UTC (30 dias por padrao). Zero de duracao com zero de amostras significa ausencia de dados elegiveis. |
| Maior permanencia ativa | `oficina_os_status_mais_antiga_seconds`, por status. |
| Processamento e integracoes | Contadores `oficina_os_processamento_erros_total` e `oficina_integracao_requisicoes_total`, com conjuntos pequenos de labels. |

Os intervalos concluidos de Diagnostico, Execucao e Finalizacao sao a base do tempo medio. Reentradas em diagnostico criam novos intervalos e replay idempotente nao duplica historico. OS legadas sem tempos reais nao recebem valores ficticios. O painel usa os dados disponiveis e nao comprova cobertura retrospectiva de periodos sem historico.

**CPU/memoria desta stack Compose sao do processo/JVM.** A [extensao Kubernetes de recursos](kubernetes/RESOURCES.md) acrescenta coleta historica de CPU/memoria dos nodes, pods e containers via kubelet, com TLS e RBAC restrito. A reproducao dessa coleta em nuvem permanece pendente.

## Logs e traces correlacionados

A API grava JSON ECS com `correlation_id` e identificadores de trace/span. O collector acompanha somente `/var/log/oficina/api.json` no volume compartilhado readonly e o envia ao endpoint OTLP nativo do Loki. Nao usa Docker socket nem monta `/var/lib/docker`.

No Explore/Loki, consultar `{service_name="oficina-api"}` e filtrar pelo correlation ID conhecido. O corpo JSON e preservado e o datasource tem link derivado de `trace.id`, `traceId` ou `trace_id` para Tempo. IDs de trace/correlacao sao valores para pesquisa, nao labels Prometheus ou labels Loki de alta cardinalidade. A API deve excluir CPF, senha, JWT e destinatarios dos logs e atributos de trace antes da coleta.

Traces entram por OTLP e sao enviados a `tempo:4317`. No Tempo, consultar o trace ID de uma chamada conhecida ou usar a busca no painel. Autenticacao e a requisicao posterior com JWT podem ser traces separados; nao carregar contexto de trace no JWT. Uma query 200 de JWKS nao comprova sozinha ingestao de logs/traces.

## Alertas locais

As regras sao avaliadas pelo **Prometheus** a cada cinco segundos e aparecem no painel Grafana `Alertas ativos` e em [Prometheus Alerts](http://127.0.0.1:19090/alerts). Nao ha canal SMTP/Slack ou notificacao externa configurado nesta etapa.

| Regra | Condicao local |
|---|---|
| `OficinaApiIndisponivel` | Scrape da API falha por 30 segundos. |
| `OficinaFalhaProcessamentoOS` | Houve aumento do contador de falha tecnica de OS nos ultimos cinco minutos. |
| `OficinaFalhaIntegracao` | Houve aumento do contador de erro SMTP/JWKS nos ultimos cinco minutos. |
| `OficinaOSDemorada` | Maior permanencia ativa por status excede 86400 segundos por 30 segundos. |
| `BusinessMetricsQueryUnavailable` | Consulta SQL de agregados falha por 30 segundos; snapshot em cache nao deve ocultar a indisponibilidade. |

Esses limiares curtos sao de demonstracao e precisam de ajuste por status/ambiente antes de producao. Recusa de orcamento e CPF invalido nao devem ser classificados como falha tecnica por si so. Um alerta por increase pode continuar ativo ate seu evento sair da janela; nao e defeito de resolucao.

Teste de disponibilidade deve interromper somente a API do laboratorio, aguardar firing e retornar o processo para observar resolved. Nao parar banco, gateway ou aplicacoes alheias para simular esse alerta. Nenhum teste de falha e executado automaticamente pelo preparador desta stack.

## Validar e operar

Validacao estatica sem Docker, segredos ou rede:

```powershell
python -m pip install -r requirements-check.txt
python check_observability_config.py
```

O CI da infraestrutura executa essa validacao. Ela confere exposicao loopback, imagens fixadas, volume de logs somente leitura, encadeamento OTLP, fontes e indicadores do painel e regras de alerta; nao comprova ingestao real. A validacao runtime deve conferir target UP, query de negocio, dashboard provisionado, logs/traces da mesma chamada e o ciclo firing/resolved de alerta controlado.

```powershell
docker compose ps
docker compose logs --tail 30 otel-collector
docker compose down
```

`down` preserva os volumes; a rede e o volume de logs externos nao sao destruidos. Prometheus guarda ate 24h/limite configurado de tamanho e Tempo usa retencao de 24h. Loki rejeita amostras mais antigas que 24h, mas esta configuracao nao habilita exclusao automatica dos arquivos ja ingeridos: revisar espaco e retenção antes de uso prolongado. Nao usar `down -v` sem querer apagar as evidencias locais desta stack. Os dados de negocio e historico de status continuam no PostgreSQL da API, independentemente do backend de telemetria.

## Versoes e fontes

Versoes/digests foram confirmados no registro Docker e nas fontes oficiais; nao sao tags `latest`. A validacao da configuracao e da integracao local ainda precisa acompanhar atualizacoes de versao.

- [Prometheus 3.16.0](https://github.com/prometheus/prometheus/releases/tag/v3.16.0).
- [Grafana 13.3.0](https://github.com/grafana/grafana/releases/tag/v13.3.0).
- [Tempo 2.10.10](https://github.com/grafana/tempo/releases/tag/v2.10.10).
- [Loki 3.7.11](https://github.com/grafana/loki/releases/tag/v3.7.11).
- [Collector Contrib 0.166.0](https://github.com/open-telemetry/opentelemetry-collector-releases/releases/tag/v0.166.0).
- [Loki: ingestao de logs OpenTelemetry](https://grafana.com/docs/loki/latest/send-data/otel/).
- [OpenTelemetry File Log Receiver](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/receiver/filelogreceiver).

Cloud, autenticacao/TLS entre componentes, alta disponibilidade, retencao gerenciada, dados de todos os componentes e recursos Kubernetes precisam de sua propria validacao. Esta stack nao anuncia esses requisitos como concluidos.

### Media por OS e status

Para cada status, selecionar intervalos com inicio conhecido e fim >= agora UTC menos N dias e fim < agora UTC. Somar as duracoes por OS/status, depois calcular a media dessas somas entre as OS distintas da amostra. Reentradas da mesma OS aumentam sua duracao somada, sem multiplicar seu peso na media. Intervalos abertos, futuros e legados de inicio desconhecido ficam fora do calculo.

`OBSERVABILITY_STATUS_WINDOW_DAYS` configura N entre 1 e 365; padrao 30. O seletor de tempo do Grafana muda o historico exibido do gauge, nao a janela SQL. Manter a configuracao igual entre replicas. Os paineis de amostras e janela contextualizam a media: zero sem amostras nao indica atendimento instantaneo. O FunctionTimer antigo `oficina_os_tempo_status_seconds_sum/count` continua disponivel para compatibilidade e conta intervalos de todo o historico; nao e a media por OS e deixou de alimentar esse painel.

### Verificacao runtime dos 18 paineis

A stack Compose foi iniciada a partir destes fontes com configuracao privada explicita. Grafana HTTP local confirmou o UID `oficina-operacao-local` e 18 paineis; as 15 consultas Prometheus do dashboard retornaram sucesso pela fonte provisionada. A media e as amostras retornaram seis series por status, e a janela retornou uma serie com valor 30; `oficina_observabilidade_consulta_sucesso=1`. Tempo e Loki confirmaram o mesmo trace ID e UUID de correlacao da requisicao de verificacao.

Evidencias regeneraveis: `oficina-api/target/grafana-runtime-check.log` e `target/grafana-panels-runtime.json` no laboratorio; targets nao sao fontes versionadas. CI do commit `80ef951`: [execucao aprovada 48892207525](https://github.com/tatytur89/oficina_ddd/actions/runs/48892207525). A versao numerica interna do Grafana pode diferir do JSON provisionado; UID, paineis e consultas foram conferidos diretamente.

Esta evidencia e de Compose, nao de coleta observavel Kubernetes. Tambem nao afirma que todos os alertas estao inativos: uma regra pode permanecer ativa por uma OS antiga ou pela janela de avaliacao. Os testes anteriores de firing/resolved de OS demorada e indisponibilidade continuam sendo evidencias distintas.

Repetir o verificador a partir da raiz do repositorio, usando a API Compose em loopback:

```powershell
python fase3/oficina-api/scripts/check_observability.py --gateway http://127.0.0.1:18089 --timeout 90
```

O comando foi repetido com sucesso nesta revisao. A conferencia visual manual dos graficos e opcional e nao foi apresentada como teste de UI executado.

## Modulo Kubernetes local validado

O [modulo dedicado](kubernetes/README.md) instala Prometheus/Grafana no namespace `oficina-observability-fase3` e descobre somente os Pods API Ready/Running no namespace `oficina-fase3`, porta management. A verificacao real confirmou dois Pods API Ready e exatamente dois targets UP, SQL disponivel em ambas as replicas, 15 paineis/15 consultas Prometheus, janela 30 e cinco regras saudaveis. Prometheus e Grafana ficaram Ready; reaplicacao preservou o Secret administrativo. Evidencia regeneravel: `target/kubernetes-metrics-final-check.log` na raiz do laboratorio, fora dos fontes versionados.

Compose conserva seus 18 paineis incluindo logs/traces. A baseline Kubernetes usa 15 paineis apenas Prometheus; a [extensao completa](kubernetes/TELEMETRY.md) agora acrescenta Loki, Tempo, Collector central e sidecars de log, totalizando 18 paineis. CPU/memoria seguem sendo do processo/JVM, nao de nodes/pods. Instrumentacao local de Auth/banco/gateway foi validada na extensao de componentes; carga nos ambientes de nuvem permanece pendente. A extensao de recursos Kubernetes acrescenta as metricas de nodes/pods descritas abaixo. Regras saudaveis nao significam necessariamente alertas inativos ou notificacao externa entregue.

### Extensao completa Kubernetes validada

A extensao em [TELEMETRY.md](kubernetes/TELEMETRY.md) passou no apply e reapply, preservando o Secret. Os cinco Deployments de observabilidade ficaram Ready; os dois Pods API ficaram Ready com dois containers cada. O checker confirmou dois targets UP, 18 paineis, 15 consultas Prometheus, janela 30 e cinco regras saudaveis, alem do log JSON e trace da mesma requisicao API no Loki/Tempo Kubernetes. A verificacao independente foi repetida com sucesso usando somente port-forwards dos Services Kubernetes e uma GET de informacao.

Evidencia local regeneravel: `target/kubernetes-telemetry-check.log`. 44 testes sem cluster foram aprovados; a etapa anterior de baseline metrics-only teve 16 testes e 15 paineis, preservada como opcao separada. CI confirmado de `16108f6`: [execucao 49036177469](https://github.com/tatytur89/oficina_ddd/actions/runs/49036177469). Esta evidencia historica nao incluiu teste visual de UI nem todos os componentes; a extensao de componentes abaixo amplia a coleta, sem comprovar alta disponibilidade; os backends usam emptyDir local.

## Carga HPA local validada

[Procedimento de carga](kubernetes/HPA.md): limite configurado 400 RPS, 24 workers, 180 segundos; vazao efetiva 308,63 RPS, 55.553 respostas HTTP 200 e zero erros. Pico CPU 82%, escala autonoma 2 -> 3 -> 2 Pods Ready, sem mudar spec HPA, imagem ou template. Retorno estavel em 252,5 segundos totais (aproximadamente 72,5 segundos de cooldown). Relatorio `fase3/oficina-infra-kubernetes/target/hpa-load-summary.json` na raiz do laboratorio; a verificacao completa posterior em `target/kubernetes-post-hpa-telemetry.log` tambem passou.

Suite atual: 89 testes de observabilidade aprovados; os 16 testes da baseline metrics-only sao evidencia historica. Instrumentacao local de Auth/banco/gateway concluida; capacidade/escala cloud e canais externos de notificacao continuam pendentes. O teste local nao exercitou o maximo de cinco replicas nem demonstra capacidade de producao.

## Recursos de nodes e pods no Kubernetes

A extensao [RESOURCES.md](kubernetes/RESOURCES.md) acrescenta um dashboard de oito paineis, separado dos 18 da aplicacao. Aplicacao e reaplicacao passaram: dois kubelets UP com TLS verificado, oito consultas com dados reais, CPU/memoria conferidas em 10 Pods Ready e 12 containers da Fase 3. O RBAC efetivo negou proxy, Secrets, exec e metricas de nodes fora da lista. A suite atual tem 89 testes offline aprovados; logs/traces da API continuaram correlacionados apos a extensao. CPU em cores e memoria working set em bytes; nao representa percentual de capacidade fisica nem cAdvisor completo. Auth/banco/gateway locais estao instrumentados conforme a extensao de componentes; nuvem continua pendente.

## Instrumentacao local de Auth, banco e gateway concluida

A [extensao de componentes](kubernetes/COMPONENTS.md) acrescenta 12 paineis no dashboard `oficina-componentes`, separado dos 18 da API e oito de recursos Kubernetes. Auth HTTP possui metricas privadas de resultados/latencia, consulta ao banco e uptime, logs JSON seguros e SDK OpenTelemetry. PostgreSQL fornece apenas metricas operacionais, com role propria read-only, sem SELECT nas tabelas de negocio; nao coleta SQL logs, query samples, top queries ou planos. O gateway fornece metricas privadas, JSON no stdout e traces OTLP. Seus logs nao sao enviados ao Loki.

O checker real `target/components-final-check.log` passou: tres targets e 12 consultas com dados; mesma cadeia gateway -> Auth SERVER -> lookup DB CLIENT comprovada com trace ID e parent IDs, log Auth no Loki e stdout gateway correlacionados, privacidade conferida e `api_token_accepted=true`. O span DB e CLIENT da Auth, nao instrumentacao SERVER do PostgreSQL. Nenhum dado de autenticacao ou credencial faz parte desta documentacao.

Gates desta etapa: 72 testes da observabilidade, quatro testes dos wrappers, oito do helper Banco e 65 testes Maven da Auth aprovados. O CI remoto confirmado e do commit `16108f6`, [execucao 49036177469](https://github.com/tatytur89/oficina_ddd/actions/runs/49036177469); os ajustes novos ainda nao foram commitados nem demonstrados nessa execucao. Relatorios em target sao regeneraveis e nao acompanham os fontes.

Esta etapa fecha a pendencia de instrumentacao LOCAL de Auth/banco/gateway. Permanecem canais externos de notificacao, reconciliacao final de docs/diagramas, IaC e deploy validado em nuvem, quatro repositorios remotos e ativacao de CD pelo owner. A Auth executada por HTTP nao comprova Lambda implantada; CI aprovado nao comprova CD opt-in executado.

## Validacao dos alertas locais

[Procedimento, evidencias e limites](kubernetes/ALERTS.md): cinco regras originais, sete cenarios/23 assercoes promtool e 89 testes offline aprovados. Entrega interna via Alertmanager/webhook; nenhum canal externo configurado. Quatro testes Java de emissao adicionais aprovados, sem envio de e-mail. O canario usa metricas sinteticas em Prometheus separado e preserva a janela de cinco minutos.
