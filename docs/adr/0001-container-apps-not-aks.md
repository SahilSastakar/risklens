# 0001 Container Apps, not AKS

- Context: three small services, a 3-day build, and a $176 credit.
- Decision: Azure Container Apps on the consumption profile. KEDA scaling and revisions come built in.
- Alternatives: AKS gives full Kubernetes control, but cluster upgrades, node pools and ingress setup would take most of the build time and cost money while idle.
- Consequences: less control over networking and node sizing. The free monthly grant covers light use, and apps scale to zero.
