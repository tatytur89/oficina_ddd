# Observabilidade local — Fase 3

A API fornece métricas Prometheus, logs JSON ECS e traces OpenTelemetry. A stack de visualização pertence ao projeto `oficina-infra-kubernetes`, diretório `local/observability`; os projetos comunicam-se por rede e volume Docker explícitos, sem ler credenciais uns dos outros.

## Iniciar a API instrumentada

No diretório da API, com Java 21, Python e Docker:

```powershell
./mvnw.cmd -B verify -Ddependency-check.skip=true
python scripts/package_migrations.py
docker compose -f docker-compose.yaml -f docker-compose.observability.yaml run --rm migrations
docker compose -f docker-compose.yaml -f docker-compose.observability.yaml up --build -d
```

As migrações são aditivas; preservar o volume existente. O overlay habilita exportação OTLP e amostragem de 100% para demonstração local. A configuração padrão sem overlay não exige backend de traces.

A stack de observabilidade deve usar a rede `oficina-fase3-local_default` e o volume `oficina-fase3-logs`, criado pelo overlay. O processo Java grava como UID 1001; o coletor lê esse volume sem montar o socket Docker. Métricas ficam na porta interna de gerenciamento 9090, sem publicação no host. O gateway não encaminha `/actuator`.

## Validar

Após iniciar também o gateway, a Function e a stack de observabilidade:

```powershell
python scripts/check_observability.py
```

Consultar o README da stack para portas, dashboards, regras de alerta, retenção e opções do verificador. O SMTP permanece desabilitado. Os testes não precisam enviar e-mail nem usar dados reais.

Os recursos CPU/memória monitorados nesta etapa são do processo da aplicação. O laboratório Compose não comprova métricas de nós/pods Kubernetes ou disponibilidade de um ambiente em nuvem. A Function de autenticação ainda não exporta seus próprios spans; os traces demonstrados são da API.

## Histórico e interpretação dos indicadores

A V004 adiciona `historico_status_os`. A gravação do intervalo participa da transação da OS; uma atualização sem mudança de status não abre outro intervalo, e rollback não deixa histórico órfão. Os contadores de criação são atualizados após commit.

Para OS anteriores à migração, o início real do status é desconhecido: `inicio_conhecido=false` registra apenas a observação a partir da migração. Esses intervalos não entram na média de duração; sua idade ativa é um limite inferior. Novos intervalos passam a ter início conhecido.

O total diário usa o calendário de São Paulo. O armazenamento legado de `data_abertura` é `LocalDateTime`, interpretado no fuso da JVM; o ambiente deve manter esse fuso consistente entre versões. Durações do novo histórico usam instantes absolutos.

Agregados SQL são globais e usam `max` entre réplicas nos painéis; somá-los duplicaria resultados. Contadores de processo podem ser somados com `rate`/`increase`. O cache SQL é de dez segundos; o indicador `oficina_observabilidade_consulta_sucesso` e seu alerta tornam explícita uma falha de atualização, mesmo quando o scrape continua UP.

Não usar IDs de OS, CPF, e-mail ou datas como labels. Requisições são registradas por template da rota, método, status e duração, com UUID de correlação e trace/span. SQL e mensagens detalhadas de erro do Hibernate são desabilitados para evitar dados pessoais em violações de constraints.

## Validação

Validação local em 07/12/2026: suíte completa com 532 testes aprovados e três opt-in ignorados, cobertura atendida; regressão PostgreSQL com 41 testes aprovados e nenhum ignorado. O verificador de observabilidade confirmou o mesmo trace/UUID no Tempo e no Loki, métricas coletadas e dashboard provisionado. Um fluxo HTTP sintético de oito chamadas percorreu abertura, orçamento, aprovação e entrega para gerar intervalos reais nos painéis.

Também foram observados `firing` e recuperação de `OficinaOSDemorada` (intervalo sintético atrasado, depois removido) e `OficinaApiIndisponivel` (somente a API do laboratório foi interrompida e reiniciada). O banco, a Function e o gateway permaneceram em execução. Evidências locais: `target/etapa7-alerts.json`, `target/etapa7-observability-smoke.log`, `target/etapa7-os-flow.json` e `target/postgres-flows-summary.json`; esses artefatos não contêm credenciais e são regeneráveis, não fontes versionadas.

## Referências

- [Spring Boot 4.1: tracing e exportação OTLP](https://docs.spring.io/spring-boot/4.1/reference/actuator/tracing.html).
- [Spring Boot: logs estruturados](https://docs.spring.io/spring-boot/reference/features/logging.html#features.logging.structured).

## Media por OS/status em janela UTC

O dashboard provisionado passa a ter 18 paineis. A media usa `oficina_os_tempo_status_os_seconds{status}`: primeiro soma duracoes de intervalos fechados conhecidos por OS/status e depois calcula a media entre OS distintas. `oficina_os_tempo_status_os_amostras{status}` expoe o denominador e `oficina_os_tempo_status_janela_dias` informa a janela. Cada OS pesa uma vez em cada status, mesmo se houver reentrada.

O recorte considera fim >= agora UTC menos N dias e fim < agora UTC; exclui intervalos abertos, futuros e com inicio desconhecido. N vem de `OBSERVABILITY_STATUS_WINDOW_DAYS`, padrao 30 e limites de 1 a 365 dias. O seletor de tempo Grafana nao altera o recorte SQL. Zero de duracao e zero de amostras significam ausencia de OS elegiveis, nao processamento instantaneo. A idade dos intervalos ativos permanece separada.

Os novos gauges sao agregados globais de banco: usar max entre replicas, nunca somar valores replicados. Em falha de consulta, o ultimo snapshot pode permanecer; observar `oficina_observabilidade_consulta_sucesso`. Os antigos `oficina_os_tempo_status_seconds_sum/count` continuam expostos para compatibilidade, como soma/contagem historica de intervalos, e nao alimentam mais a media por OS do dashboard.
