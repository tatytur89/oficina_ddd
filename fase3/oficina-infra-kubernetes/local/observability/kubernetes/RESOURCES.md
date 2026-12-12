# CPU e memoria dos nodes, pods e containers

Esta extensao acrescenta coleta autenticada de `/metrics/resource` dos dois kubelets do cluster kind local. Prometheus armazena o historico, e Grafana recebe um dashboard separado, `oficina-kubernetes-recursos`, com oito paineis. Os 18 paineis da aplicacao e os datasources Loki/Tempo permanecem provisionados.

CPU e apresentada em cores, calculada pela taxa dos contadores de CPU; memoria representa working set em bytes. Nao sao percentuais da capacidade fisica, requests/limits, nem todas as metricas do cAdvisor. Os nodes deste laboratorio sao containers kind. O painel de pods/containers seleciona API/Auth, banco de teste, observabilidade, ingress e kube-system; outras series de recursos do cluster podem ser consultadas no Prometheus.

## Aplicar e conferir

Depois de instalar e validar a [telemetria completa](TELEMETRY.md), executar neste diretorio:

```powershell
python resources.py --render
python resources.py --apply --kubeconfig C:/caminho/cluster/.generated/kubeconfig --context kind-oficina-local-fase3
python check_resources.py --kubeconfig C:/caminho/cluster/.generated/kubeconfig --context kind-oficina-local-fase3
python check_telemetry.py --kubeconfig C:/caminho/cluster/.generated/kubeconfig --context kind-oficina-local-fase3
```

O render inclui placeholders vazios de trust; o apply le os certificados publicos diretamente dos IDs dos containers Docker ja validados pelo ownership. Usar o helper para preencher esses certificados; aplicar o render diretamente deixa a coleta sem trust valido. Nao ha novas imagens ou exporters. Este modulo nao altera o template da API nem o HPA. Aplicar novamente `resources.py` depois de atualizar o laboratorio com `telemetry.py`, que configura somente a etapa anterior.

O acesso Grafana continua pelo encaminhamento loopback descrito no [README](README.md#acessar). Abrir `http://127.0.0.1:18093/d/oficina-kubernetes-recursos` enquanto esse processo estiver ativo. O Prometheus usa os mesmos Services internos do laboratorio.

## TLS e permissoes

O certificado de cada kubelet kind contem seu nome DNS e uma CA local. O helper aceita somente arquivos PEM publicos, limitados em tamanho, sem chaves privadas ou conteudo adicional. Monta o trust no Prometheus em modo somente leitura e configura `server_name` e CA por node; a conexao usa o IP interno e porta 10250 com verificacao X509/hostname ativa. Nao usa `insecure_skip_verify`. Atualizacao do trust altera o checksum do template e reinicia o Prometheus; se os certificados forem rotacionados, reaplicar o helper.

O token projetado da ServiceAccount Prometheus autentica a coleta. O ClusterRole permite somente descobrir nodes (`get/list/watch`) e ler `nodes/metrics` (`get`) para os dois nomes conhecidos. Nao concede `nodes/proxy`, execucao de comandos, logs ou Secrets. Continua existindo o Role anterior de leitura de Pods da API. Todos os recursos recebem labels de ownership; objetos preexistentes de outro dono sao recusados antes do apply.

## Verificacao

O checker confirma duas series/targets unicos, CPU/memoria finitas, amostras recentes e ausencia de erro interno do kubelet. Compara os Pods Ready da Fase 3 e seus containers regulares com as series de CPU e memoria. Confere o dashboard publicado e executa suas oito consultas com dados reais. Tambem verifica a configuracao TLS efetivamente carregada e usa `auth can-i` para comprovar leitura das metricas dos nodes conhecidos e negacao de proxy, Secrets, exec e metricas de um node fora da lista.

O kubeconfig do operador precisa poder verificar essas permissoes por impersonacao, como o administrador do kind usado no laboratorio. O checker nao le tokens/Secrets e fecha seus encaminhamentos temporarios ao terminar ou falhar. Sao necessarias amostras suficientes para `rate(...[1m])`; o verificador aguarda ate seu timeout. Dados ausentes nao sao interpretados como zero.

O CI executa testes offline e render sem acessar cluster, Docker ou certificados privados. O apply continua explicito. Retencao e persistencia seguem os limites locais da telemetria; esta validacao nao comprova AWS, capacidade maxima ou instrumentacao funcional de Auth/banco/gateway. As metricas de recursos desses pods nao substituem seus traces e indicadores de negocio.

## Evidencia local

Aplicacao e reaplicacao passaram. Dois kubelets UP com TLS verificado, zero erros de coleta e as oito consultas do novo dashboard retornaram dados reais. Foram conferidos CPU e memoria de 10 Pods Ready da Fase 3 e 12 containers, alem dos dois nodes. O RBAC efetivo confirmou os acessos permitidos e as negacoes de proxy, Secrets, exec e metricas fora da lista. A suite offline tem 57 testes aprovados, com revisao por agentes. A checagem posterior da telemetria da aplicacao tambem passou com 18 paineis e log/trace da mesma requisicao correlacionados.
