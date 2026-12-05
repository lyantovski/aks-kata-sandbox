# Network boundaries and egress control

> Documentation only: nothing here is deployed by the scripts. Treat it as design notes and examples for hardening this preview/learning setup.

## Current state of this repo

| | |
|---|---|
| CNI | Azure CNI **Overlay**, Azure dataplane (`networkPlugin: azure`, `networkPluginMode: overlay`) |
| Network policy engine | **none**: `NetworkPolicy` objects would be accepted but **not enforced** |
| Outbound | cluster Load Balancer SNAT (`outboundType: loadBalancer`) |
| Sandbox egress | **unrestricted**. Kata VMs (code-interpreter sessions, AIO workspaces) can reach any internet host, other pods, and node/Azure endpoints |
| Sandbox ingress | any pod in the cluster can reach the session/workspace port (AIO additionally requires the API key) |

Kata isolates the **kernel**, not the **network**. A Kata pod still gets a normal pod IP and its traffic leaves through the host-side network interface, so network policy is enforced **outside the guest VM**, where the agent can't tamper with it. That is exactly where egress control belongs.

## Threat model for agent sandboxes

An agent (or prompt-injected content it reads) controls everything inside its VM: the browser, the shell, `curl`, `git`. Egress control limits what it can do with that:

- **Data exfiltration:** uploading repo contents, notes or the AIO API key to an arbitrary host.
- **Lateral movement:** calling other pods, the orchestrator, the Kubernetes API server, or internal services in the VNet (Key Vault and Blob private endpoints).
- **Cloud metadata abuse:** `169.254.169.254` (IMDS) can hand out tokens for the **node's** managed identities (kubelet/AcrPull), and `168.63.129.16` is the Azure platform endpoint. Sandboxes have no workload identity, but the node does.
- **Scenario drift:** a browser task needs some websites; a coding task needs GitHub and a package registry. Neither needs "the whole internet".

In-sandbox settings (for example AIO's `PROXY_INCLUDE` / `PROXY_EXCLUDE`, or Chromium flags) are **convenience, not a boundary**: the agent can change or bypass them.

## Best practices

1. **Default-deny** ingress and egress for every sandbox namespace, then allow explicitly.
2. **Allow DNS only to CoreDNS** (`kube-system/kube-dns`, port 53). Even then DNS can tunnel data, so prefer DNS-aware policy (Cilium) or a filtering resolver for high-risk workloads.
3. **Block metadata and platform endpoints** (`169.254.169.254/32`, `168.63.129.16/32`), the **API server**, the **pod/service CIDRs** (`10.244.0.0/16`, `10.0.0.0/16`) and the **private-endpoint subnet** (`172.16.2.0/24`) from sandbox pods.
4. **Ingress only from the control plane:** sessions accept traffic only from `sandbox-portal`, AIO workspaces only from `workspaces-portal` (port 8080).
5. **Allowlist by hostname (FQDN), per scenario.** IP allowlists break with CDNs. Give each scenario its own template/warm pool (for example `aio-browser`, `aio-coding`) so pods carry distinct labels that policies can select.
6. **Keep credentials out of the sandbox** (already done here). Egress control is defense in depth, not a substitute.
7. **Log and review denies:** proxy logs, Cilium/Hubble flow logs or Azure Firewall logs. Alert on spikes.
8. **Fixed egress IPs** (NAT Gateway or Azure Firewall) so allowlisted SaaS/APIs can trust the cluster's outbound address.
9. Solution 1 code-interpreter sessions need **no egress at all**: deny everything except ingress from the portal.

## Options

| Option | Layer | Per-pod FQDN allowlist | Changes to this cluster | Notes |
|---|---|---|---|---|
| **A. Calico or Azure NPM + allowlist egress proxy** | L3/L4 policy + L7 decision in the proxy | yes (in the proxy) | `az aks update --network-policy calico` (**reimages all node pools**) | Works with the current CNI. NPM is legacy (Linux support ends Sept 2028), so prefer Calico |
| **B. Azure CNI powered by Cilium + ACNS** | L3/L4 + **FQDN** + **L7** in the dataplane | yes, native (`toFQDNs`) | dataplane upgrade to Cilium (reimage) + `--enable-acns --acns-advanced-networkpolicies L7` | Recommended by AKS for Linux. ACNS is a paid add-on. **Validate Kata VM Isolation v2 (preview) with the Cilium dataplane before relying on it** |
| **C. Azure Firewall + UDR** (`outboundType: userDefinedRouting`) | L3–L7 at the VNet edge, FQDN application rules, TLS inspection on Premium | per **source subnet/IP group**, not per pod | new outbound type, firewall in a hub VNet | Central audit and fixed egress IP. Put the Kata pool in its own subnet to give sandboxes their own rule set. Combine with A or B for intra-cluster rules |
| **D. In-sandbox proxy settings only** (`PROXY_INCLUDE/EXCLUDE`) | none | no enforcement | none | Not a security boundary; useful only as a hint to the agent |

### Which engine does L7 or FQDN policy?

| Engine on AKS | L3/L4 | FQDN (hostname) egress | L7 (HTTP) | Notes |
|---|---|---|---|---|
| Azure NPM | ✅ | ❌ | ❌ | Legacy, being retired |
| Calico (AKS-managed, open source) | ✅ | ❌ | ❌ | AKS enforces only Kubernetes `networking.k8s.io/NetworkPolicy`; Calico-specific policy CRDs aren't supported by AKS |
| Calico Enterprise / Calico Cloud (Tigera, paid) | ✅ | ✅ DNS policy | ✅ Envoy-based | Self-managed product, supported by Tigera, not by AKS |
| Calico open source + Istio | ✅ | ❌ | ✅ via the service mesh | Adds a full service mesh to the cluster |
| Azure CNI powered by Cilium + ACNS | ✅ | ✅ `toFQDNs` | ✅ | AKS-managed. ACNS is a paid add-on |

So with the AKS-managed Calico (Option A), the **egress proxy** makes the hostname/L7 decision. Calico only ensures that the proxy is the sole way out.

### A. Current CNI: NetworkPolicy + allowlist egress proxy

The proxy runs as a normal (runc) pod. It allows `CONNECT host:443` only for allowlisted hostnames: Squid, Envoy, or a small stdlib proxy in the style of this repo's other apps. The NetworkPolicy makes it the only way out. Optionally, the proxy maps the client pod IP to its `SandboxClaim` and its `ws.aks.azure.com/kind` label to apply a browser- or coding-specific allowlist.

```
 AIO workspace (Kata VM)                      egress-proxy (runc)                    Internet
  Chromium / git / npm  ──CONNECT host:443──▶  allowlist per scenario  ──allowed──▶  learn.microsoft.com
  PROXY_SERVER=http://egress-proxy:3128         log allow / deny        ──403─────▶  (anything else)
  direct connections ──────────────✖ blocked by NetworkPolicy (only DNS + proxy allowed)
```

Example scenario allowlists:

| Scenario | Allowed hosts (example) |
|---|---|
| browser | `learn.microsoft.com`, `*.learn.microsoft.com`, `github.com`, `*.githubusercontent.com` |
| coding | `github.com`, `codeload.github.com`, `registry.npmjs.org` |
| anything else | denied (for example `example.com`, `bing.com`), shown as `ERR_TUNNEL_CONNECTION_FAILED` in Chromium |

NetworkPolicy for the workspaces (`k8s/agent-workspaces`, needs an engine):

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: aio-workspace-boundary
  namespace: agent-workspaces
spec:
  podSelector:
    matchLabels: {app: aio-workspace}
  policyTypes: [Ingress, Egress]
  ingress:
    - from:
        - podSelector: {matchLabels: {app: workspaces-portal}}
      ports: [{protocol: TCP, port: 8080}]
  egress:
    - to:   # DNS via CoreDNS only
        - namespaceSelector: {matchLabels: {kubernetes.io/metadata.name: kube-system}}
          podSelector: {matchLabels: {k8s-app: kube-dns}}
      ports: [{protocol: UDP, port: 53}, {protocol: TCP, port: 53}]
    - to:   # the allowlist proxy is the only way out
        - podSelector: {matchLabels: {app: egress-proxy}}
      ports: [{protocol: TCP, port: 3128}]
# Everything else (internet, IMDS 169.254.169.254, 168.63.129.16, API server, other pods,
# private endpoints) is denied because this policy selects the pod and has no other egress rule.
```

Point the browser and tools at the proxy in the `SandboxTemplate` container env. AIO's `PROXY_SERVER` is documented [here](https://github.com/agent-infra/sandbox/blob/main/website/docs/en/guide/advanced/proxy-network.md):

```yaml
env:
  - {name: PROXY_SERVER, value: "http://egress-proxy.agent-workspaces.svc:3128"}
  - {name: HTTPS_PROXY, value: "http://egress-proxy.agent-workspaces.svc:3128"}   # git, npm, curl
  - {name: NO_PROXY, value: "localhost,127.0.0.1"}
```

Changing the template env changes container identity, so workspace snapshots taken before the change can't be restored afterwards.

The same pattern for Solution 1 (`sandbox-demo`) is simpler: `podSelector: {app: code-interpreter}`, ingress from `app: sandbox-portal` on 8080, and **no egress rules at all**.

Enable an engine on this cluster (disruptive: all node pools are reimaged simultaneously):

```bash
az aks update -g rg-sandbox-kata -n sandbox-kata-aks-v2 --network-policy calico
```

### B. Cilium + ACNS: FQDN and L7 policy without a proxy

With Azure CNI powered by Cilium and Advanced Container Networking Services, the dataplane enforces hostname allowlists itself. Cilium learns the IPs behind allowed names from the DNS answers it proxies:

```yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: aio-browser-egress
  namespace: agent-workspaces
spec:
  endpointSelector:
    matchLabels: {app: aio-workspace, scenario: browser}   # one template/pool per scenario
  egress:
    - toEndpoints:                         # DNS through CoreDNS, inspected by Cilium
        - matchLabels: {"k8s:io.kubernetes.pod.namespace": kube-system, "k8s:k8s-app": kube-dns}
      toPorts:
        - ports: [{port: "53", protocol: ANY}]
          rules:
            dns: [{matchPattern: "*"}]
    - toFQDNs:
        - matchName: learn.microsoft.com
        - matchPattern: "*.learn.microsoft.com"
        - matchName: github.com
      toPorts:
        - ports: [{port: "443", protocol: TCP}]
```

```bash
# new cluster: --network-plugin azure --network-plugin-mode overlay --network-dataplane cilium --enable-acns
az aks update -g rg-sandbox-kata -n sandbox-kata-aks-v2 --network-dataplane cilium      # reimages nodes
az aks update -g rg-sandbox-kata -n sandbox-kata-aks-v2 --enable-acns --acns-advanced-networkpolicies L7
```

L7 rules (HTTP method/path) inspect plaintext HTTP. For HTTPS, FQDN filtering decides by destination name. Method/path rules over TLS need TLS interception, so use a proxy or Azure Firewall Premium.

## References

- [Network policies in AKS (engines and comparison)](https://learn.microsoft.com/azure/aks/use-network-policies)
- [Network security best practices for AKS](https://learn.microsoft.com/azure/aks/network-policy-best-practices)
- [FQDN filtering](https://learn.microsoft.com/azure/aks/container-network-security-fqdn-filtering-concepts) · [L7 policy](https://learn.microsoft.com/azure/aks/container-network-security-l7-policy-concepts) · [Advanced Container Networking Services](https://learn.microsoft.com/azure/aks/use-advanced-container-networking-services)
- [Upgrade to Azure CNI powered by Cilium](https://learn.microsoft.com/azure/aks/upgrade-aks-ipam-and-dataplane)
- [Limit egress traffic with Azure Firewall](https://learn.microsoft.com/azure/aks/limit-egress-traffic)
- [AIO Sandbox outbound proxy](https://github.com/agent-infra/sandbox/blob/main/website/docs/en/guide/advanced/proxy-network.md)
