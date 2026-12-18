# Deployment comparison: local Docker Compose vs two cloud options

We compare our current local deployment with two cloud options on AWS (the same ideas apply to
Azure and Google Cloud). **We give cost drivers, not prices**: prices change and depend on region;
get the numbers for your exact choice from the official calculator (https://calculator.aws/).

| | A. Local: Docker Compose on a team laptop (now) | B. One cloud virtual machine (EC2) running the same compose file | C. Managed containers (ECS Fargate) + managed PostgreSQL (RDS) + managed Redis (ElastiCache) |
|---|---|---|---|
| What runs where | All 5 containers on one laptop | All 5 containers on one VM | API and worker as Fargate tasks behind a load balancer; database and Redis as managed services |
| Change from today | None | Almost none: copy the compose file, add a domain and HTTPS | Image registry (ECR), task definitions, network setup, secrets in Secrets Manager |
| **Cost drivers** | Laptop electricity only | VM size × hours, disk, outbound traffic | Per vCPU-second and GB-second of every task, RDS instance + storage + backups, ElastiCache node, load balancer hours, NAT gateway, traffic |
| Rough cost order | ~0 | Low, fixed every month | Highest of the three, grows with traffic |
| **Scaling** | Limited by one laptop: measured ~23 payments/s (`quality-analysis.md`) | Vertical: a bigger VM (more vCPUs). Horizontal needs manual work | Horizontal and automatic: add API tasks when CPU is high; database can scale up or add read replicas |
| Can it reach 100 payments/s? | No (CPU bound) | Yes with a ~16-vCPU VM, but then it is one big machine | Yes: e.g. 3 API tasks × 4 vCPU + 4-vCPU database, more on the busiest day of the month |
| **Availability risk** | Laptop off = PayLink off; no backups | One VM = single point of failure; we must do backups and patching | Multi-zone database with automatic failover, tasks restarted automatically, managed backups |
| **Security risk** | Not reachable from outside; secrets in a local `.env` | We patch the OS; must open ports carefully; secrets in env vars on the VM | Provider patches the platform; IAM roles and Secrets Manager; private subnets for the database |
| Operational effort | Lowest | Medium (we are the operators) | Medium-high to set up, low to run |
| Deploy and rollback | `scripts/deploy.sh` (health check, previous image tag) | Same script over SSH, or a self-hosted GitHub runner on the VM | Rolling deploy of a new task definition; rollback = previous revision; health check by the load balancer |
| Good for | Course demo, development | A small pilot with few users | Production with real money and peak days |

## Recommendation

- **Now (course):** A. It is free, the pipeline deploys to it through a self-hosted runner, and it
  is enough to demonstrate correctness, failures and rollback.
- **Pilot:** B. The same compose file, so almost no work; accept one machine as a risk.
- **Production:** C. PayLink holds customers' money, so the database must not be a single machine
  without failover, and the busiest day needs automatic horizontal scaling. Our stateless API and
  separate worker (ADR-0001, ADR-0004) move to C without code changes; only configuration changes
  (`DATABASE_URL`, `REDIS_URL`, secrets).
