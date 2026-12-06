# Cloudflare Tunnel and SSH: facts

## Tunnel

- `cloudflared` opens outbound connections to Cloudflare; traffic then flows both ways. The
  origin needs no public IP and can block all inbound traffic.
- Several `cloudflared` replicas can serve one tunnel; each uses its nearest data centre.
- Remotely-managed tunnels (configuration held by Cloudflare; dashboard, API, Terraform) are
  recommended. Locally-managed ones (`cloudflared tunnel create <name>`, configuration on
  disk) are for development, testing or legacy setups.

## DNS for a tunnel

- The hostname is a CNAME to `<UUID>.cfargotunnel.com`.
- That target only proxies for DNS records in the same Cloudflare account.
- With the tunnel stopped, the record stays and visitors get error 1016.
- Locally-managed: `cloudflared tunnel route dns <uuid-or-name> <hostname>` creates the
  record; it needs `cert.pem`.

## SSH through Access with client-side cloudflared

Server: on the tunnel's *Routes* tab, publish an application on a subdomain with service type
SSH and `localhost:22` (or another host's `:22`); a self-hosted Access application in front of
it is recommended.

Client: install `cloudflared`, then in `~/.ssh/config`:

```
Host ssh.example.com
  ProxyCommand /usr/local/bin/cloudflared access ssh --hostname %h
```

`ssh <user>@ssh.example.com` makes `cloudflared` open a browser to sign in with the identity
provider. The binary path depends on the OS and installer.

## Sources (read on 2026-12-06)

- <https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/>
- <https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/routing-to-tunnel/dns/>
- <https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/local-management/>
- <https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/use-cases/ssh/ssh-cloudflared-authentication/>
