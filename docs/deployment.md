# Deploy MeetPlan on one IaaS VM

The application and proxy run on the same Linux VM. SQLite persists in a Docker
volume. No managed database, load balancer or additional data disk is required.
The team 25 VM was created on 3 December 2026 in `Resource_Group_25-27`.
The initial public health check returned HTTP 200 at
`http://40.74.68.168/api/health`. This is HTTP until a hostname and TLS are
configured; use demonstration accounts only until then.

## Azure DTETI configuration

Use exactly one VM for team 25 in the shared resource group:
`reguler-kelompok-25`, `Standard_B2ls_v2`, Ubuntu Server LTS, one Standard SSD LRS or
Standard HDD LRS OS disk no larger than 32 GiB, and one Standard SKU public IP.
Use a standard NSG. Allow TCP 80/443 publicly. SSH is currently closed; if
enabled, restrict port 22 to the operator's IP. Do not add NAT Gateway, Load
Balancer, Application Gateway or Azure Firewall.
The course permits starting this VM from 3 December for the 4 December 2026
presentation. Coordinate shutdown with the assistants after assessment.

## Install and run

On the VM, clone the repository and select the implementation branch:

```bash
git clone --branch 544012 https://github.com/arimbiarumsari/MeetPlan.git
cd MeetPlan
bash deploy/bootstrap.sh
```

Open `http://PUBLIC_IP` from another device. Check `/api/health`. The proxy uses
port 80 by default. For automatic public HTTPS, point an owned domain's DNS A
record to the VM and run:

```bash
SITE_ADDRESS=meetplan.your-domain.example sudo -E docker compose -f deploy/compose.yml up -d
```

Replace the example domain with the actual domain. Caddy needs ports 80 and 443
reachable for certificate issuance. HTTP on a public IP is suitable only for
non-sensitive demonstration accounts; use HTTPS for real credentials.

## Verify and maintain

```bash
sudo docker compose -f deploy/compose.yml logs --tail=100
curl --fail http://PUBLIC_IP/api/health
sudo docker compose -f deploy/compose.yml restart
sudo bash deploy/backup.sh /tmp/meetplan-backup.db
```

Confirm that an event created before restart remains visible afterward. Save
the backup outside the VM before teardown. Never run `down -v` unless you intend
to remove application data. The initial bootstrap completed on the team 25 VM.

## Network architecture

```mermaid
flowchart LR
    Browser[Remote browser] -->|TCP 80 or 443| NSG[Public IP and NSG]
    NSG --> Proxy[Caddy on Linux VM]
    Proxy -->|Docker network HTTP 8000| App[FastAPI and static frontend]
    App --> Scheduler[Rule based interval scheduler]
    App --> DB[(SQLite persistent volume)]
```

The browser sends JSON HTTP requests with a bearer session to FastAPI. The
proxy forwards them over the private Docker network. Only the proxy publishes
web ports; database and application port 8000 are not exposed publicly.
