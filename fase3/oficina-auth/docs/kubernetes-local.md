# Autenticacao no Kubernetes local

Este laboratorio executa o mesmo adaptador HTTP da Function em um Deployment. Nao representa uma Lambda em nuvem. O adaptador Lambda e seu pacote continuam disponiveis para o deploy serverless posterior.

Usar exclusivamente o cluster `oficina-local-fase3`, contexto `kind-oficina-local-fase3` e namespace `oficina-fase3`. Os helpers exigem kubeconfig explicito, endpoint loopback e nomes dos nodes do laboratorio. O cluster legado `oficina-local` nao e adotado.

Ordem de instalacao:

1. Infra Kubernetes cria cluster e addons; infra Banco cria PostgreSQL no namespace `oficina-db-test-fase3`.
2. O projeto API aplica seu pacote de migracoes, incluindo a view `public.auth_clientes_v1`, antes de iniciar a API.
3. Infra Banco executa `scripts/configure_kubernetes_auth_reader.py --kubeconfig CAMINHO --context kind-oficina-local-fase3 --output CAMINHO_PRIVADO`, criando um papel novo somente de leitura da view. A configuracao resultante e fornecida explicitamente ao Auth.
4. Construir e carregar a imagem deste projeto; criar chaves RSA novas para este laboratorio.
5. Instalar Auth com os inputs explicitos; concluir API e gateway pelo projeto API.

No diretorio deste projeto, depois de `mvnw verify`:

```powershell
docker build -t oficina-auth:fase3-local .
kind load docker-image oficina-auth:fase3-local --name oficina-local-fase3
java -cp target/oficina-auth.jar br.com.fiap.auth.config.KeyGenerator .generated/kubernetes-keys
python scripts/deploy_kubernetes_local.py --kubeconfig CAMINHO --context kind-oficina-local-fase3 --database-config CAMINHO_PRIVADO --key-directory .generated/kubernetes-keys
```

O gerador recusa sobrescrever chaves. O deploy aplica Secrets por stdin sem imprimir valores e monta as chaves como somente leitura, com grupo 1001. `kid` e derivado da chave publica, preservando estabilidade entre reaplicacoes. O helper carrega a imagem local no cluster e anota o PodTemplate com um hash de imagem/configuracao/chaves: alteracoes provocam rollout, reaplicacoes identicas preservam a revisao. O processo roda sem root, sem token de ServiceAccount, sem privilegios adicionais e com filesystem somente leitura, exceto `/tmp`.

O Service interno `oficina-auth:8080` oferece token CPF e JWKS. Readiness/liveness consultam JWKS, que nao depende do banco. Falha no banco impede emissao do token com 503; o probe de chaves publicas continuar UP nao demonstra disponibilidade do banco. O gateway e a API verificam os fluxos de autenticacao na validacao integrada.

Nao copiar `.generated`, kubeconfig, credenciais ou chaves privadas ao Git. Alterar uma credencial em Secret nao altera a senha do papel no PostgreSQL. Rotacao precisa atualizar o papel e o Secret de forma coordenada.
