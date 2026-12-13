# Cloud delivery identity and API registry

Independent Terraform root, not yet applied to AWS. Creates one immutable ECR API repository, one GitHub OIDC deployment role and one namespace-scoped EKS access entry/policy association per environment. It reuses the existing cluster and shared GitHub OIDC provider; it does not create or modify platform networking, the OIDC provider, cluster authentication mode, Lambda, database or application secrets.

## Inputs and outputs

Inputs: `aws_region`, `environment` (`dev` or `prod`), `cluster_name`, `github_oidc_provider_arn`, mandatory exact `oidc_subject`; optional `project_name` (default oficina-ddd), `github_repository` (default tatytur89/oficina_ddd).

Outputs: `deployment_role_arn`, `ecr_repository_url`, `ecr_repository_name`, `ecr_registry`, `aws_region`, `cluster_name`, `namespace`, `github_environment`, `oidc_subject`. Namespaces are fixed to oficina-dev/oficina-prod; GitHub environments are fixed to oficina-cloud-dev/oficina-cloud-prod. They are distinct from the local oficina-fase3 laboratory.

Configure the partial S3 backend with separate encrypted state keys and locking for dev/prod. Backend credentials/configuration remain private outside Git. Never copy applied states, adopt existing roles/repositories automatically or destroy resources to reorganize directories.

## Identity and least privilege

The role trusts only sts:AssumeRoleWithWebIdentity from the one existing token.actions.githubusercontent.com provider in this AWS account. Both audience sts.amazonaws.com and the full subject use StringEquals, never StringLike/wildcards. The subject is an explicit operator-confirmed input: legacy names or immutable owner/repository IDs must match exactly this repository and environment. Repositories created after July 15, 2026 or migrated to immutable subjects can use owner@ID/repository@ID. Do not guess the format or print the JWT. Configure protected GitHub environments, branch restrictions and required reviewers before enabling delivery; environment-based subjects do not independently restrict a branch in IAM.

IAM permissions: ECR authentication token (Resource * required by that API), image upload/read/digest inspection only in the API repository, and eks:DescribeCluster only for the selected cluster. No IAM administration, iam:PassRole, Lambda, Secrets Manager, database, ECR deletion, Kubernetes cluster creation or Terraform deployment permissions are granted to the delivery role. ECR tags are IMMUTABLE, force_delete=false and scan-on-push enabled. A repeated release must verify/reuse the existing digest rather than replacing a SHA tag.

EKS association uses AmazonEKSAdminPolicy with type=namespace and exactly one namespace, not AmazonEKSClusterAdminPolicy or cluster scope. Namespace administration includes reading/writing namespace resources and Secrets; use a namespace exclusively owned by this application. No Kubernetes groups are added to gain additional RBAC grants. Avoid independently binding this role to cluster-wide permissions.

## Prerequisites and validation

An authorized infrastructure operator must apply this root; the resulting deployment role cannot self-provision these resources. The existing cluster must have authentication mode API or API_AND_CONFIG_MAP, match the selected account/region and expose an endpoint reachable from the chosen runner. The current platform source uses API_AND_CONFIG_MAP. The existing OIDC provider must have the GitHub URL and STS audience. Preconditions reject mismatched identity/cluster settings; they do not enable access by modifying the cluster.

A separate privileged bootstrap must create the owned namespace, required CRDs/TargetGroupBinding support, platform resources, runtime secrets and migration prerequisites. Namespace-scoped AdminPolicy does not authorize creating namespaces or cluster-scoped resources. EKS does not check that the namespace already exists when associating this policy. Connectivity and node ECR pull permissions must also be prepared and smoke-tested separately. This root alone does not implement an application deploy or prove GitHub cloud CD.

```powershell
terraform init -backend=false
terraform fmt -check -recursive
terraform validate
terraform test
```

All tests use Terraform >=1.17.1 mock_provider with override_during=plan and command=plan. They do not call AWS. Eight cases verify exact legacy/immutable identity, namespace-scoped access, repository protection and rejection of foreign repository/environment/provider account, unsupported cluster authentication wrong OIDC audience and a cluster belonging to another environment. Real provisioning needs existing IDs, a reviewed plan and the authorized AWS account; no AWS apply was performed here.

Official references: [GitHub OIDC AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws), [EKS access-policy scoping](https://docs.aws.amazon.com/eks/latest/userguide/access-policies.html).
