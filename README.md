# AWS MySQL Cluster with Gatekeeper & Proxy

Infrastructure-as-code in Python that deploys a **replicated MySQL cluster on AWS EC2** behind a two-layer **Gatekeeper → Proxy** security pattern, then benchmarks three read-routing strategies. A single command provisions everything, configures it over SSH, runs the benchmarks and tears it down.

## Architecture

```
            Internet
               │  HTTP :5000 + API key
        ┌──────▼──────┐   Gatekeeper (internet-facing)
        │  Gatekeeper │   • API-key auth  • SQL validation / injection filtering
        └──────┬──────┘
               │  private network only
        ┌──────▼──────┐   Proxy (trusted host)
        │    Proxy    │   • routes writes → manager, reads → workers
        └──┬───┬───┬──┘   • routing modes: direct | random | customized (lowest ping)
           │   │   │
   ┌───────▼┐ ┌▼───────┐ ┌▼───────┐
   │ MySQL  │ │ MySQL  │ │ MySQL  │
   │Manager │→│Worker 1│ │Worker 2│   source → replica replication (Sakila DB)
   └────────┘ └────────┘ └────────┘
```

Each tier has its own **security group**: only the Gatekeeper's API port is open to the internet, while the Proxy (port 5000) and MySQL (port 3306) accept traffic only from inside the VPC.

## What it does

1. **Provisions** security groups, an SSH key pair and 5 EC2 instances with **boto3**
2. **Configures** each node with templated cloud-init user data: MySQL install, Sakila sample DB, Flask services
3. **Sets up replication**: manager as source, two workers as replicas (configured over SSH with Paramiko)
4. **Gatekeeper** (Flask): authenticates requests and rejects dangerous SQL (`DROP`, `TRUNCATE`, unscoped `DELETE`/`UPDATE`, `GRANT`, `UNION SELECT` injection, file read/write…)
5. **Proxy** (Flask): sends writes to the manager and reads to a worker chosen by the active strategy:
   - **Direct**: always the manager
   - **Random**: random worker
   - **Customized**: the worker with the lowest measured ping
6. **Benchmarks**:
   - `sysbench` on each standalone MySQL node
   - 1,000 reads + 1,000 writes per routing mode, sent concurrently with `asyncio`/`aiohttp` through the Gatekeeper, reporting total time, average latency, success count and host distribution
7. **Cleans up**: press Enter at the end and `cleanup.py` terminates the instances and removes the security groups

## Project layout

```
main.py                 orchestration: provision → configure → benchmark
instances.py            EC2, security groups, key pair, user-data rendering
init.py                 credentials loading and boto3 session
scripts/setup_replication.py
templates/              gatekeeper.py / proxy.py / MySQL / sysbench templates
benchmark.py            concurrent cluster benchmark
cleanup.py              tears everything down
documents/report.pdf    write-up with benchmark results
```

## Run it

Requires Python 3.12 and an AWS account (or AWS Academy Learner Lab).

1. Create `aws_credentials.txt` next to `main.py` (it is git-ignored):
   ```ini
   [default]
   aws_access_key_id=...
   aws_secret_access_key=...
   aws_session_token=...   # only for temporary credentials
   ```
2. Run:
   ```bash
   python main.py      # deploy, configure, benchmark; press Enter at the end to tear down
   ```

📹 Demo video: https://youtu.be/7Knz5yN5cIY

---
Python · AWS EC2 · boto3 · MySQL replication · Flask · Paramiko · asyncio · sysbench
