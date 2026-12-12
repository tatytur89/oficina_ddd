# Validacao do HPA sob carga local

`check_hpa_load.py` gera uma carga HTTP de leitura limitada e observa o controlador existente. Nao altera replicas, requests/limits, politica do HPA ou recursos da aplicacao. O teste exige baseline estavel com duas replicas Ready e CPU abaixo do alvo; usa o HPA real da API, configurado entre 2 e 5 replicas com alvo CPU de 70%.

## Executar

No diretorio deste guia, com os requisitos do [laboratorio Kubernetes](TELEMETRY.md):

```powershell
python check_hpa_load.py --kubeconfig C:/caminho/cluster/.generated/kubeconfig --context kind-oficina-local-fase3 --workers 24 --rps 400 --duration 180
```

O kubeconfig e seu owner.json devem identificar o laboratorio ja existente. Alem da identidade do cluster, o script verifica se a porta HTTP corresponde ao binding loopback do control-plane. O padrao e `127.0.0.1:8091`, com Host fixo `oficina-fase3.local`. Nao aceita URL externa, caminho arbitrario, token ou credenciais.

Limites aceitos: 1..24 workers, 1..500 requisicoes por segundo no total, 60..240 segundos de carga e 60..360 segundos de observacao apos a parada. O cliente envia apenas `GET /api/v1/info`, nao segue redirects e descarta os corpos apos validar a resposta. O dispatch respeita um teto global por janela de um segundo, em pequenos lotes limitados pelos workers (maximo 24), sem acumular credito para compensar atrasos; capacidade dos workers e tempo de resposta podem reduzir a taxa efetiva. O relatorio distingue RPS configurado de RPS efetivamente alcancado. A ferramenta nao mede capacidade maxima ou SLO de producao.

## Criterios de aprovacao

1. Partir de duas replicas Ready, rollout observado e metricas CPU ativas.
2. Observar durante a carga HPA desejando mais de duas replicas e mais de duas efetivamente Ready.
3. Interromper o trafego e observar retorno autonomo a duas replicas atuais, desejadas e Ready, estaveis em tres amostras consecutivas.
4. Manter as identidades do Deployment/HPA, template da API e politica do HPA inalterados, disponibilidade minima de duas replicas e taxa de erro HTTP ate 1%.

O script aborta a emissao quando detecta cinco ou mais erros com taxa acima de 1%, disponibilidade abaixo de duas replicas ou mudancas concorrentes no ambiente. Fecha os workers/conexoes e observa o cooldown sem forcar escala. O aumento de replicas desejadas enquanto novos Pods inicializam e esperado; apenas replicas Ready contam para comprovar o aumento.

O relatorio regeneravel fica em `oficina-infra-kubernetes/target/hpa-load-summary.json`; esse diretorio e ignorado pelo Git. Contem amostras de CPU/replicas, condicoes do HPA, contagens HTTP e resultados de escala/retorno, sem corpos, credenciais ou dados de clientes. Sem aumento real ou retorno dentro do prazo, o resultado e falha/inconclusivo. Uma GET leve pode nao exigir escala; isso nao autoriza fabricar evidencia alterando o HPA.

A CPU do HPA considera o Pod, incluindo o coletor de logs. A amostragem de traces local e 100%, portanto o custo observado inclui a telemetria. Este teste nao comprova escalabilidade AWS, estresse do banco nem resistencia a falhas de nodes; esses cenarios pertencem aos ambientes finais.

## Evidencia registrada

A execucao com 24 workers, teto de 400 req/s e 180 segundos de carga passou: 55.553 respostas HTTP 200, zero erros e taxa efetiva de 308,63 req/s. O pico de CPU observado pelo HPA foi 82%; o controlador aumentou de duas para tres replicas, todas Ready, e retornou autonomamente a duas. As tres amostras finais estaveis terminaram em 252,5 segundos desde o inicio, aproximadamente 72,5 segundos depois da parada da carga. Politica do HPA, imagem e template da API permaneceram iguais.

A checagem integrada posterior tambem passou: dois targets UP, 18 paineis, log/trace da mesma requisicao e links de correlacao funcionando. A suite offline tem 44 testes aprovados. O CI executa somente esses testes, sem disparar carga automaticamente.

Execucoes iniciais alcancaram apenas cerca de 62 req/s e nao exigiram novas replicas; foram registradas como inconclusivas. O gerador passou a usar lotes pequenos com orcamento global por janela de um segundo para superar a granularidade de agendamento observada no Windows. Esses resultados nao sao apresentados como falha do HPA nem como capacidade maxima do sistema.
