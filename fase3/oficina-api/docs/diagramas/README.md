# Diagramas atuais e alvo da Fase 3

Revisao baseada no codigo, nas migrations V001 a V004 e nos manifests versionados. Nao pressupoe nova leitura do PDF. Os arquivos Mermaid sao fontes editaveis.

| Visualizacao | Fonte editavel | Escopo e estado |
|---|---|---|
| [Modelo de dados](modelo-dados.svg) | [Mermaid](modelo-dados.mmd) | Schema PostgreSQL real V001 a V004 confrontado com JPA |
| [Autenticacao e abertura](autenticacao-abertura-os.svg) | [Mermaid](autenticacao-abertura-os.mmd) | Fluxo cliente implementado com Auth HTTP no laboratorio Kubernetes |
| [Kubernetes local](componentes-laboratorio-kubernetes.svg) | [Mermaid](componentes-laboratorio-kubernetes.mmd) | Laboratorio kind isolado com observabilidade Kubernetes e entrega local de alertas |
| [Observabilidade Kubernetes](observabilidade-kubernetes.svg) | [Mermaid](observabilidade-kubernetes.mmd) | Coleta real por componente, dashboards, logs/traces e webhook privado |
| [Alvo AWS](componentes-alvo-aws.svg) | [Mermaid](componentes-alvo-aws.mmd) | Arquitetura futura; nao comprova Lambda, Gateway ou EKS em operacao |

Os SVGs sao vetoriais e podem ser ampliados. Foram renderizados e conferidos visualmente. Para atualizar uma imagem com Mermaid CLI 12.2.0 e um Chromium disponivel, executar nesta pasta:

```powershell
mmdc -i modelo-dados.mmd -o modelo-dados.svg -c mermaid-config.json --no-font-embed
```

Repetir para as outras fontes. O arquivo de estilo evita labels HTML e mantem texto SVG nativo, permitindo visualizacao no GitHub sem depender de configuracoes privadas do navegador.

## Modelo fisico e relacoes logicas

Linhas continuas indicam FKs SQL existentes: itens e historico apontam para a OS. Linhas pontilhadas indicam relacoes logicas verificadas na aplicacao ou referencias historicas de catalogo, sem FK SQL. IDs cliente_id e veiculo_id da OS, cliente_id do veiculo e IDs de catalogo nos itens nao possuem essas constraints no DDL. A cardinalidade logica nao promete integridade referencial fisica.

Os itens preservam snapshots de nomes, codigo e precos. Remover um catalogo nao apaga esse historico. As FKs ordem_servico_id dos itens sao nullable no DDL V001, embora o fluxo da aplicacao associe os itens a uma OS; no historico V004 a OS e obrigatoria. Hibernate ddl-auto=validate nao substitui os indices e constraints das migrations. Usuarios administrativos nao se relacionam automaticamente com clientes.

public.auth_clientes_v1 e uma VIEW somente de leitura, nao entidade gravavel: projeta exclusivamente cliente_id, cpf e status de clientes, filtrando documento de onze digitos. Inclui ATIVO e INATIVO para a Auth decidir; exclui CNPJ. O usuario tecnico recebe acesso apenas a view por bootstrap explicito depois da V003. A API permanece dona da escrita; V003 revoga permissoes da view de PUBLIC. O indice UNIQUE clientes.documento atende a consulta por CPF.

## Historico e tempo

V004 usa TIMESTAMP WITH TIME ZONE em inicio e fim, mapeados como Instant. Possui CHECK fim >= inicio, indice (status, fim) e UNIQUE parcial em ordem_servico_id WHERE fim IS NULL: no maximo um intervalo aberto por OS. Criacao e transicao persistem na mesma transacao da OS; repetir o status nao cria intervalo. Historico nao equivale a auditoria de toda mudanca de campos.

OS preexistentes recebem inicio CURRENT_TIMESTAMP na migration e inicio_conhecido=false. Nao se inventa inicio usando a data de abertura antiga. Esses intervalos nao participam das medias de duracoes completas. Novos intervalos usam inicio_conhecido=true. Os seis estados sao RECEBIDA, EM_DIAGNOSTICO, AGUARDANDO_APROVACAO, EM_EXECUCAO, FINALIZADA e ENTREGUE; nao existe CANCELADA nessa migration.

Datas da OS e excluida_em permanecem TIMESTAMP WITHOUT TIME ZONE / LocalDateTime, sem conversao silenciosa. O laboratorio Kubernetes configura JVM UTC. A metrica diaria converte os limites do dia America/Sao_Paulo para o timezone de armazenamento da JVM. Migrar o timezone historico exige decisao e validacao proprias. excluida_em representa exclusao logica existente, nao cancelamento nem remocao do historico.

## Limites das visoes

A Auth no laboratorio e servidor HTTP Java em Pod, mesmo contendo adaptador Lambda no codigo. Traefik usa entrada loopback 8091, publica JWKS e limita /api/v1/auth/clientes/token. API e Auth usam Services internos; PostgreSQL ocupa namespace separado. A API verifica JWT e consulta novamente o status do cliente antes de autorizar; o gateway nao substitui esse controle.

A stack Compose e separada da implantacao Kubernetes, que tambem foi aplicada e validada. No cluster, Prometheus coleta API/Auth/Traefik diretamente e dois kubelets com TLS e RBAC restrito; estatisticas operacionais PostgreSQL passam pelo Collector. Sidecars enviam logs JSON API/Auth ao Loki; traces seguem ao Tempo. Logs do gateway permanecem somente no stdout, e o span de banco e CLIENT da Auth, sem span SERVER PostgreSQL nativo. Management 9090 nao passa pelo Ingress de negocio.

Grafana possui 18 paineis da API, oito de recursos e 12 de componentes. As cinco regras Prometheus encaminham firing/resolved ao Alertmanager e receptor webhook privados; nao ha canal externo. O canario isolado confirmou dez transicoes com as regras originais e janela real de cinco minutos, sem interromper API/banco. [Procedimento e limites](../../../oficina-infra-kubernetes/local/observability/kubernetes/ALERTS.md).

Homologacao e producao AWS, estados e deployments precisam de comprovacao propria; testes locais e diretorios Terraform nao demonstram isso. O CI dos quatro componentes foi aprovado no commit `6c4e956`; o CD opt-in depende do owner e ainda nao comprova entrega automatica.
