# Observabilidade no Kubernetes local

A configuracao atual usa a [telemetria completa](TELEMETRY.md) seguida da [coleta de recursos de nodes/pods](RESOURCES.md). O passo inicial continua sendo `telemetry.py --apply` e `check_telemetry.py`, com kubeconfig/context explicitos conforme esse guia. A extensao acrescenta logs/traces da API e dashboard completo de 18 paineis. Abaixo permanece a baseline metrics-only (15 paineis) para uso deliberadamente restrito. Aplicar a baseline depois da extensao substitui a configuracao Grafana pela versao somente metricas.

Este laboratorio instala Prometheus e Grafana no namespace `oficina-observability-fase3` do cluster kind ja existente `oficina-local-fase3`. A descoberta coleta cada Pod Ready/Running da API no namespace `oficina-fase3`, somente na porta `management`. Nao usa a API Compose como fonte.

O painel `oficina-kubernetes-local` deriva do dashboard versionado: conserva os 15 paineis Prometheus e omite os tres paineis de logs/traces, que dependem de outra entrega. Grafana tem apenas o datasource Prometheus. CPU e memoria continuam sendo do processo/JVM; esta baseline nao inclui o kubelet; a extensao RESOURCES.md acrescenta CPU/memoria dos nodes e Pods. Instrumentacao funcional dos demais componentes e uma entrega separada.

## Aplicar somente a baseline de metricas

Requisitos: Python com `../requirements-check.txt`, Docker e kubectl; cluster e API prontos. A partir deste diretorio:

```powershell
python metrics.py --render
python metrics.py --apply --kubeconfig C:/caminho/cluster/.generated/kubeconfig --context kind-oficina-local-fase3
python check_metrics.py --kubeconfig C:/caminho/cluster/.generated/kubeconfig --context kind-oficina-local-fase3
```

Informar o kubeconfig real do laboratorio. O arquivo `owner.json` deve estar ao lado dele: identidade do Docker Engine, IDs completos dos dois nodes, raiz proprietaria e porta loopback do control-plane precisam corresponder. Configuracoes com plugins externos de credenciais sao recusadas. Recursos preexistentes sem os labels de ownership deste modulo nao sao adotados.

As imagens herdam versao e digest do Compose versionado. Se o acesso ao registry pelo kind estiver lento, adicionar `--load-cached-images` ao apply importa as imagens ja presentes no Docker para os dois nodes, somente `linux/amd64`. Esse modo nao baixa imagens e nao altera seus digests. O importador preserva e verifica o index OCI original, nomeia a referencia para o runtime e carrega somente a plataforma linux/amd64; evita exigir plataformas ausentes do cache do Docker Desktop.

Uma senha administrativa aleatoria e criada diretamente no Secret `oficina-grafana-admin`, sem arquivo local, stdout ou Git. Reaplicacoes preservam o Secret; tipo/chave e ownership sao conferidos antes das alteracoes. O acesso anonimo e somente Viewer. O token do Prometheus possui Role somente `get/list/watch pods` no namespace da API; Grafana nao monta token. Nao ha ClusterRole, Docker socket, hostPath, NodePort ou ingress.

ConfigMaps sao construidos dos fontes existentes, sem copias independentes do dashboard ou alertas. Checksums no template provocam recriacao quando a configuracao muda. Armazenamento usa `emptyDir`: recriar o Pod perde historico Prometheus e estado Grafana. O dashboard e reprovisionado. Esta escolha e de laboratorio e nao representa persistencia/alta disponibilidade de producao.

## Acessar

Abrir dois terminais, mantendo os processos de encaminhamento ativos:

```powershell
kubectl --kubeconfig C:/caminho/cluster/.generated/kubeconfig --context kind-oficina-local-fase3 -n oficina-observability-fase3 port-forward --address=127.0.0.1 service/prometheus 19091:9090
kubectl --kubeconfig C:/caminho/cluster/.generated/kubeconfig --context kind-oficina-local-fase3 -n oficina-observability-fase3 port-forward --address=127.0.0.1 service/grafana 18093:3000
```

Prometheus: `http://127.0.0.1:19091`. Grafana: `http://127.0.0.1:18093/d/oficina-kubernetes-local`. As portas diferem das do Compose. Encerrar os processos fecha os acessos; os Services permanecem internos.

O checker abre portas loopback livres temporarias, compara os targets com os Pods Ready atuais (minimo dois), rejeita targets duplicados, verifica SQL disponivel em cada replica, gauges finitos e janela igual, paineis iguais ao fonte, consultas Prometheus e cinco regras saudaveis. Encerra seus proprios encaminhamentos inclusive em falha. Alertas inativos podem retornar series vazias. Avaliacao saudavel das regras nao comprova disparo/recuperacao nem notificacao externa.

Durante rollout, a descoberta Pod pode manter brevemente um Pod em encerramento enquanto ainda estiver Ready/Running; nao existe label nativo de deletion timestamp nesse discovery. O checker exclui Pods com deletionTimestamp e so passa quando os targets convergem para o conjunto Ready estavel. Nao usar essa verificacao como garantia de ausencia de amostras transitorias durante rollout.

## Validacao sem cluster

```powershell
python -m unittest discover -s . -p 'test_*.py'
python metrics.py --render
```

Esses gates integram o CI raiz e o workflow independente de infraestrutura. O apply permanece explicito e separado do CD opt-in; nao exige acesso a AWS. Logs/traces da API estao disponiveis e validados pela extensao completa; nao fazem parte desta baseline. Instrumentacao local de Auth/banco/gateway concluida na extensao COMPONENTS.md; persistencia remota e carga na nuvem continuam pendentes. A coleta local de recursos esta disponivel na extensao RESOURCES.md.

## Evidencia local registrada

Apply e reaplicacao passaram, preservando o Secret. O checker executado no cluster confirmou dois Pods API Ready, dois targets UP, 15 paineis e 15 consultas aprovadas, janela de 30 dias e cinco regras saudaveis. Prometheus e Grafana ficaram Ready. Os 16 testes offline tambem passaram. Relatorios regeneraveis ficam em `target/` e nao acompanham os fontes; a verificacao nao afirma teste visual de UI, disparo de todos os alertas ou deploy AWS.

## Evidencia da extensao completa

Apply e reapply aprovados com Secret preservado, cinco Deployments de observabilidade Ready e dois Pods API Ready com dois containers cada. `check_telemetry.py` confirmou dois targets UP, 18 paineis/15 consultas Prometheus, janela 30, cinco regras saudaveis e log/trace da mesma requisicao API no Loki/Tempo Kubernetes. Evidencia regeneravel: `target/kubernetes-telemetry-check.log` na raiz do laboratorio. 44 testes locais passaram; a baseline anterior tinha 16 testes. Isso nao afirma disparo de todos os alertas, teste visual dos paineis nem telemetria dos demais componentes.

## Carga HPA local validada

[Procedimento de carga](HPA.md): limite configurado 400 RPS, 24 workers, 180 segundos; vazao efetiva 308,63 RPS, 55.553 respostas HTTP 200 e zero erros. Pico CPU 82%, escala autonoma 2 -> 3 -> 2 Pods Ready, sem mudar spec HPA, imagem ou template. Retorno estavel em 252,5 segundos totais (aproximadamente 72,5 segundos de cooldown). Relatorio `fase3/oficina-infra-kubernetes/target/hpa-load-summary.json` na raiz do laboratorio; a verificacao completa posterior em `target/kubernetes-post-hpa-telemetry.log` tambem passou.

Suite atual: 72 testes de observabilidade aprovados; os 16 testes da baseline metrics-only sao evidencia historica. Instrumentacao local de Auth/banco/gateway concluida; capacidade/escala cloud e cenarios restantes de alertas continuam pendentes. O teste local nao exercitou o maximo de cinco replicas nem demonstra capacidade de producao.

## Extensao de recursos validada

Ver [RESOURCES.md](RESOURCES.md): oito paineis adicionais com CPU/memoria dos dois nodes e dos Pods/containers, autenticacao e TLS verificado, RBAC minimo e coleta real conferida. A suite atual tem 72 testes aprovados. Os 18 paineis da aplicacao e a correlacao Loki/Tempo continuam funcionando.

## Instrumentacao local de Auth, banco e gateway concluida

A [extensao de componentes](COMPONENTS.md) acrescenta 12 paineis no dashboard `oficina-componentes`, separado dos 18 da API e oito de recursos Kubernetes. Auth HTTP possui metricas privadas de resultados/latencia, consulta ao banco e uptime, logs JSON seguros e SDK OpenTelemetry. PostgreSQL fornece apenas metricas operacionais, com role propria read-only, sem SELECT nas tabelas de negocio; nao coleta SQL logs, query samples, top queries ou planos. O gateway fornece metricas privadas, JSON no stdout e traces OTLP. Seus logs nao sao enviados ao Loki.

O checker real `target/components-final-check.log` passou: tres targets e 12 consultas com dados; mesma cadeia gateway -> Auth SERVER -> lookup DB CLIENT comprovada com trace ID e parent IDs, log Auth no Loki e stdout gateway correlacionados, privacidade conferida e `api_token_accepted=true`. O span DB e CLIENT da Auth, nao instrumentacao SERVER do PostgreSQL. Nenhum dado de autenticacao ou credencial faz parte desta documentacao.

Gates desta etapa: 72 testes da observabilidade, quatro testes dos wrappers, oito do helper Banco e 65 testes Maven da Auth aprovados. O CI remoto confirmado e do commit `1c1ef3e`, [execucao 49022347787](https://github.com/tatytur89/oficina_ddd/actions/runs/49022347787); os ajustes novos ainda nao foram commitados nem demonstrados nessa execucao. Relatorios em target sao regeneraveis e nao acompanham os fontes.

Esta etapa fecha a pendencia de instrumentacao LOCAL de Auth/banco/gateway. Permanecem canais externos de notificacao, reconciliacao final de docs/diagramas, IaC e deploy validado em nuvem, quatro repositorios remotos e ativacao de CD pelo owner. A Auth executada por HTTP nao comprova Lambda implantada; CI aprovado nao comprova CD opt-in executado.

## Entrega local de alertas

Ver [ALERTS.md](ALERTS.md): Alertmanager e webhook internos, cinco regras originais, sete cenarios/23 assercoes promtool e canario isolado com janela real de cinco minutos. A API nao e interrompida e nenhum e-mail e enviado. A instrumentacao existente permanece preservada.
