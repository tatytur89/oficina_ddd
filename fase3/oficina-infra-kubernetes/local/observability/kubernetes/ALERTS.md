# Alertas e entrega local

O modulo `alerts.py` estende a instrumentacao de componentes com Alertmanager e um receptor webhook interno. Services ClusterIP, imagens fixadas por digest, containers sem root e sem token Kubernetes. Nao envia e-mail, Slack ou mensagens externas. Mantem os tres dashboards existentes.

## Reproducao

Executar no projeto de infraestrutura, depois da instrumentacao descrita em [COMPONENTS.md](COMPONENTS.md), com Python/PyYAML, Docker e kubectl disponiveis:

```powershell
python local/observability/check_alert_rules.py
python -m unittest discover -s local/observability/kubernetes -p 'test_*.py'
python local/observability/kubernetes/alerts.py --apply --load-cached-images --kubeconfig $clusterConfig --context kind-oficina-local-fase3
python local/observability/kubernetes/check_alert_delivery.py --kubeconfig $clusterConfig --context kind-oficina-local-fase3
```

`$clusterConfig` deve apontar explicitamente ao kubeconfig do cluster local pertencente a esta instalacao. A reaplicacao pode omitir `--load-cached-images`. Renderizacao offline: `alerts.py --render`. O CI executa promtool e os testes offline; nao executa apply nem injeta falhas no cluster.

## Evidencias e limites

As cinco regras originais permanecem inalteradas: indisponibilidade da API, falha de processamento de OS, falha de integracao, OS com mais de 86400 segundos e falha de consulta das metricas de negocio. O promtool da imagem Prometheus fixada valida sete cenarios e 23 assercoes, incluindo limiares, recuperacao, reset de contador e falha SQL com cache ainda preenchido.

Quatro testes Java adicionais verificam a emissao real das metricas de erros HTTP/processamento, SMTP e JWKS, incluindo resultados que nao devem contar como falha tecnica. SMTP usa mock: nenhum e-mail e enviado. Suite API: 546 testes, 543 aprovados, tres opt-in ignorados e gate de cobertura aprovado. Suite offline de observabilidade: 89 testes aprovados.

O checker cria um Prometheus temporario e um emissor sintetico, com nomes/labels UUID exclusivos. Carrega os bytes das regras originais, preservando a janela real de cinco minutos. Somente o Prometheus temporario coleta essas amostras; API, PostgreSQL e HPA nao recebem alteracoes nem falhas induzidas. O fluxo confirma firing e resolved para cada uma das cinco regras pelo Alertmanager e pelo receptor local. Essa verificacao demora aproximadamente seis minutos e demonstra regras/entrega, enquanto os testes Java demonstram emissao pela aplicacao.

O relatorio regeneravel `target/alert-delivery-summary.json` registra SHA das regras, UUID, transicoes e limpeza. A limpeza verifica UID e label de cada recurso criado; recusa recursos de identidade diferente. Falha ou limpeza incompleta produz exit code diferente de zero. Nao versionar relatorios ou kubeconfig.

Execucao local concluida: `status=passed`, dez transicoes recebidas (firing/resolved das cinco regras), 405,6 segundos e `cleanup=removed_owned_canary_resources`. SHA-256 das regras: `af3c53cf6ba64d2d98044a125e02d77d305112c579c1d04ec4a14dea25b8fa16`. Reaplicacao do canal passou; as verificacoes de recursos Kubernetes e de logs/traces API tambem passaram depois da instalacao.

O receptor armazena somente nome do alerta, estado, hash de deduplicacao e UUID opcional: ate 500 eventos/128 KiB, sem labels arbitrarias, CPF, JWT ou credenciais. Acesso interno, sem autenticacao adicional; nao expor por Ingress. `emptyDir` perde historico ao recriar o Pod. Alertas reais podem coexistir com os do canario, separados pelo UUID. Nao ha garantia de durabilidade de producao nem canal externo validado.
