# RBAC on GKE, read-only

Further reading (not a step), through any `books` server: book `devops-foundations`, sections `11.3.1` (roles, bindings and subjects) and `11.3.2` (least privilege and checking access).

## IAM and RBAC together

- A user may act if **either** IAM or RBAC allows it. RBAC is additive; there are no deny
  rules.
- `container.clusterViewer` grants `container.clusters.get`, which lets a user
  authenticate but does not authorise any action inside the cluster.
- Subjects: Google user → `kind: User`, name = email; IAM service account → `kind: User`,
  name = its email; Kubernetes service account → `kind: ServiceAccount`; Google Group →
  `kind: Group` (needs Google Groups for RBAC set up).

## Roles

- A Role is namespaced; a ClusterRole is not. A RoleBinding may reference a ClusterRole,
  granting it **only in the binding's namespace**.
- Built-in `view`: read-only access to most objects in a namespace; no roles or role
  bindings; **no Secrets**, because reading them exposes service account credentials (a form
  of privilege escalation).
- Subresources are named explicitly, e.g. `pods/log`.

## Good practice

- Minimal rights; namespace scope where possible; RoleBindings over ClusterRoleBindings.
- `list` and `watch` on Secrets also reveal their contents.
- Avoid wildcards: they include resource types created in the future.
- Permission to create workloads implicitly grants the Secrets, ConfigMaps and volumes they
  can mount, and the API access of any service account in the namespace.

## Example (fictitious names)

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata: {name: readers-view, namespace: web}
subjects:
- kind: Group
  name: readers@example.com
  apiGroup: rbac.authorization.k8s.io
roleRef:
  kind: ClusterRole
  name: view
  apiGroup: rbac.authorization.k8s.io
---
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata: {name: log-reader, namespace: web}
rules:
- apiGroups: [""]
  resources: ["pods", "pods/log"]
  verbs: ["get", "list"]
```

## Sources (read on 2026-12-06)

- <https://docs.cloud.google.com/kubernetes-engine/docs/how-to/role-based-access-control>
- <https://kubernetes.io/docs/reference/access-authn-authz/rbac/>
- <https://kubernetes.io/docs/concepts/security/rbac-good-practices/>
