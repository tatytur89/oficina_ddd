# Logs e traces no Kubernetes local

`telemetry.py` instala o laboratorio completo no mesmo cluster/namespace da etapa de metricas: Prometheus, Grafana, Loki, Tempo e OpenTelemetry Collector. O dashboard `oficina-kubernetes-local` passa a ter os 18 paineis e tres datasources provisionados. Os ConfigMaps derivam dos arquivos versionados do Compose; a coleta e os dados deste laboratorio sao internos ao Kubernetes.

## Aplicar e verificar

A partir deste diretorio, com os requisitos do [modulo de metricas](README.md):

```powershell
python telemetry.py --render
python telemetry.py --apply --load-cached-images --kubeconfig C:/caminho/cluster/.generated/kubeconfig --context kind-oficina-local-fase3
python check_telemetry.py --kubeconfig C:/caminho/cluster/.generated/kubeconfig --context kind-oficina-local-fase3
```

O carregamento de imagens e opcional e usa o cache local por digest; sem a flag, o kind precisa acessar os registries. Configuracao privada e ownership do cluster continuam explicitos. Nenhuma credencial e gerada em arquivos do projeto. O Secret administrativo Grafana existente e preservado. O comando exige a API ja implantada com o volume `logs` isolado e os labels de ownership da Fase 3.

Este apply configura o conjunto completo. `metrics.py --apply` configura apenas o dashboard reduzido de metricas; usar `telemetry.py` nas reaplicacoes deste laboratorio. Depois de atualizar/reimplantar a API, reaplicar e verificar a telemetria. A entrega automatica opt-in existente nao invoca este modulo; esta validacao e uma execucao local explicita.

## Caminho dos dados

Cada Pod API grava JSON ECS em seu proprio `emptyDir` de logs. O sidecar `oficina-log-collector` monta esse volume somente para leitura e acompanha apenas `/var/log/oficina/api.json`. Offsets ficam em outro `emptyDir`, limitado a 32 MiB. O sidecar envia OTLP ao collector central; este encaminha logs ao endpoint OTLP nativo do Loki e traces ao Tempo. A API envia os traces diretamente ao collector central via HTTP OTLP. A amostragem local e 100%.

O sidecar executa sem root, UID 10001/grupo 1001, sem privilegios/capabilities e com filesystem raiz somente leitura. Nao monta Secrets, token Kubernetes, logs de outras aplicacoes, hostPath ou Docker socket. Somente Prometheus conserva seu Role de leitura de Pods. O namespace da API recebe apenas o ConfigMap do sidecar e os campos de telemetria do Deployment. O patch preserva imagem da API, referencias de credenciais, probes e recursos existentes; verifica ownership, colisoes de nomes e `resourceVersion` antes de alterar o Deployment.

O nome do Pod e atributo de recurso; IDs de trace/correlacao continuam no conteudo, sem virar labels de alta cardinalidade. O pipeline nao acrescenta CPF, JWT, senha ou destinatario aos registros. Continuam valendo os filtros de dados sensiveis da aplicacao.

## Acesso e verificacao

O encaminhamento Grafana descrito no [README](README.md#acessar) abre o mesmo UID, agora com logs e traces. Os datasources usam Services ClusterIP internos. O checker abre encaminhamentos loopback temporarios somente para os Services deste cluster e os encerra ao terminar ou falhar.

Ele verifica metricas das replicas Ready, 18 paineis, 15 consultas Prometheus e cinco regras saudaveis. Em seguida envia uma unica requisicao `GET /api/v1/info` diretamente ao Service Kubernetes da API, com trace ID e correlation ID novos. Consulta Tempo e Loki ate encontrar esse trace no servico `oficina-api` e um registro JSON que contenha os dois identificadores. Nao depende do Compose nem publica portas dos backends na rede.

## Limites do laboratorio

O armazenamento de Loki, Tempo e collector e `emptyDir`, limitado a 512 MiB por backend, com `/tmp` limitado a 64 MiB. Recriar Pods perde os dados/offsets locais; historico e buffers nao representam entrega garantida ou persistencia de producao. O arquivo de logs da API continua limitado pelo volume ja existente. Retencao, TLS/autenticacao entre servicos, alta disponibilidade e armazenamento remoto precisam de configuracao propria nos ambientes finais.

O sidecar acrescenta requests/limits ao Pod; o HPA calcula CPU considerando os containers. Teste de escalabilidade sob carga, coleta kubelet/cAdvisor de nodes/pods e telemetria de Auth/banco/gateway permanecem entregas separadas. O modulo nao provisiona AWS nem comprova notificacoes externas dos alertas.

## Evidencia registrada

Aplicacao e reaplicacao passaram, preservando o Secret Grafana. Cinco Deployments de observabilidade ficaram Ready, e as duas replicas da API ficaram Ready com seus dois containers. O checker confirmou dois targets UP, 18 paineis/15 consultas, cinco regras saudaveis e log JSON/trace da mesma requisicao. Tambem verificou as tres fontes de dados e os links Loki/Tempo efetivamente carregados pelo Grafana. Os 34 testes offline passaram, incluindo a regressao do escape de variaveis desses links. A verificacao integrada foi repetida independentemente pelo agente de qualidade; nao houve teste visual de UI.
