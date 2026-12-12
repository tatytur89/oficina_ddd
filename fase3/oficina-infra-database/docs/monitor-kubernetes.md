# Leitor de estatisticas PostgreSQL no laboratorio Kubernetes

`scripts/configure_kubernetes_monitor.py` prepara somente o login `oficina_monitor` no PostgreSQL 16 do cluster kind isolado. Exige kubeconfig e contexto explicitos, marcador owner.json, Docker Engine e IDs dos dois nodes correspondentes, endpoint loopback e nodes Ready. Nao aceita plugins externos de credenciais ou adota outro cluster.

```powershell
python scripts/configure_kubernetes_monitor.py --kubeconfig C:/CAMINHO/cluster/.generated/kubeconfig --context kind-oficina-local-fase3 --output C:/DIRETORIO-PRIVADO/database-monitor.env
```

O diretorio privado deve existir previamente e estar fora de qualquer checkout Git, mesmo que ignorado. O arquivo e criado exclusivamente, com ACL aplicada antes de escrever segredos. A senha aleatoria e salva apenas nesse arquivo; o SQL usa verificador SCRAM e e enviado via stdin ao psql, nunca em argumento de processo ou stdout.

Contrato do arquivo: `DB_MONITOR_USER`, `DB_MONITOR_PASSWORD`, `DB_MONITOR_HOST`, `DB_MONITOR_NAME`. O host fixo e `postgres.oficina-db-test-fase3.svc.cluster.local`; o banco e `oficina_db`. O ambiente de observabilidade deve copiar essas credenciais para Secret privado de maneira explicita, sem versionar o arquivo.

Grants deliberados: CONNECT no banco e SELECT em pg_catalog.pg_stat_database. A role possui LOGIN, NOSUPERUSER, NOCREATEDB, NOCREATEROLE, NOINHERIT, NOREPLICATION, NOBYPASSRLS e default_transaction_read_only=on. Nao recebe pg_monitor, membership ou acesso a tabelas/views de negocio. A transacao valida permissoes sob SET ROLE antes do commit. Permissoes de leitura de catalogos e outros privilegios herdados de PUBLIC sao defaults do PostgreSQL: este helper nao revoga privilegios globais de PUBLIC nem afirma isolamento absoluto de todo catalogo. Amostragem de queries, SQL text e top queries ficam desabilitados no coletor.

O comentario de ownership e `oficina-fase3-observability`. Reexecucao com arquivo e role correspondentes verifica atributos, ownership, ausencia de membership/acesso de negocio, read-only e correspondencia da senha SCRAM, sem alterar senha ou arquivo. Role sem arquivo recusa adocao; arquivo sem role exige recuperacao manual. Falha depois de criar o arquivo preserva-o para investigar o estado do banco; nunca remover/rotacionar automaticamente.
