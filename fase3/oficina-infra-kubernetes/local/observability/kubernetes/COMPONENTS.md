# Auth, PostgreSQL e gateway no laboratorio local

Esta extensao conserva os 18 paineis da API e oito de recursos e acrescenta o dashboard `oficina-componentes`, com 12 paineis. Auth possui contadores de resultado, latencia HTTP, latencia/falhas de consulta ao banco e uptime. O gateway Traefik expoe metricas HTTP e exporta traces OTLP. PostgreSQL fornece estatisticas operacionais ao receiver do OpenTelemetry Collector.

## Preparar e aplicar

1. Instalar a imagem Auth com a instrumentacao descrita em `oficina-auth/docs/observabilidade.md`, usando o pacote validado da propria Auth.
2. Aplicar o Terraform local de addons atualizado, pelo wrapper que verifica estado/ownership e recusa recriacao/migracao do cluster. Ele habilita metricas privadas em 9100, access logs JSON e OTLP/W3C do gateway.
3. Criar a role de estatisticas pelo script de `oficina-infra-database/docs/monitor-kubernetes.md`, com arquivo privado fora de qualquer Git checkout. A role possui somente CONNECT e SELECT em pg_stat_database, sem acesso a tabelas de negocio.
4. Aplicar este modulo depois das etapas de telemetria e recursos:

```powershell
python components.py --render
python components.py --apply --kubeconfig C:/caminho/cluster/.generated/kubeconfig --context kind-oficina-local-fase3 --monitor-file C:/diretorio-privado/monitor.env
$env:OFICINA_TEST_CPF='CPF_ATIVO_DA_FIXTURE_LOCAL'
python check_components.py --kubeconfig C:/caminho/cluster/.generated/kubeconfig --context kind-oficina-local-fase3
```

O CPF e entrada privada do teste, enviado no JSON de autenticacao; nao aparece na linha de comando nem no log do terminal. O checker mantem o token somente em memoria. Nao imprimir o arquivo de monitoramento nem copiar suas credenciais para fontes ou artefatos de release. A Secret do monitor e criada em memoria; reaplicacoes conferem ownership, identidade e conteudo antes de preservar o valor existente. Divergencias recusam reset silencioso.

O apply altera somente os campos de telemetria do Deployment Auth, com controle de resourceVersion, preservando imagem, issuer, chaves e credenciais do leitor. Colisoes de mounts/volumes/portas ou configuracoes sem ownership sao recusadas. API e HPA permanecem intactos. Reaplicar esta extensao depois de um deploy Auth ou de reaplicar etapas anteriores de observabilidade, que nao conhecem este dashboard/receiver.

## Caminho dos dados e privacidade

Auth expoe `/metrics` em 9091, separada da porta de negocio 8080; Service e scrape permanecem internos ao cluster. Labels sao apenas rota classificada, metodo e resultado limitados; nao incluem CPF, JWT, URLs arbitrarias ou IDs de cliente. Seu sidecar le somente `auth.json` de um emptyDir e envia JSON ao Loki pelo collector central. O SDK real gera spans SERVER e CLIENT para lookup; nao registra SQL nem mensagens de excecao.

Traefik mantem 9100 fora dos hostPorts e do Service web. Access logs sao JSON com allowlist operacional, sem caminhos, query parameters, clientes ou headers; permanecem no stdout do gateway e sao conferidos diretamente no Kubernetes. Nao sao enviados ao Loki por este modulo. Traces gateway/Auth compartilham W3C trace context; baggage e captura de headers ficam desabilitados.

O receiver PostgreSQL usa uma credencial propria, read-only, limitada ao banco local. A coleta e somente de metricas: query samples, top queries e query plans ficam desabilitados e nao ha receiver de logs SQL conectado. O span de consulta pertence ao CLIENT Auth; nao se afirma que PostgreSQL emite spans SERVER nativos. A conexao SQL do laboratorio e interna, sem TLS, como o banco local existente; TLS gerenciado deve ser configurado no ambiente remoto. Kubelets continuam com TLS verificado.

O UP do endpoint de metricas do receiver nao comprova uma consulta SQL atual; conferir tambem as series do banco. Elas expiram no exporter apos 30 segundos sem atualizacao. CPU/memoria dos Pods, disponiveis no dashboard de recursos, permanecem separados das metricas operacionais deste modulo.

## Verificacao registrada

Tres novos alvos UP e as 12 consultas do dashboard passaram. Uma autenticacao real confirmou gateway -> Auth SERVER -> lookup CLIENT PostgreSQL no mesmo trace, com parentesco e IDs verificados. O log JSON Auth no Loki e o access log JSON do gateway referenciaram esse trace. A verificacao nao encontrou CPF, JWT ou atributos de SQL bruto nos dados inspecionados.

A suite Auth passou com 65 testes; os testes offline de configuracao/privacidade, roles e wrappers integram o CI. Nuvem, adaptador Lambda, entrega garantida de telemetria, persistencia/alta disponibilidade e testes de falha dos ambientes remotos continuam separados. O laboratorio conserva os limites de emptyDir e armazenamento das etapas anteriores.
