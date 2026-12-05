# Sentra AI — Cloud & Local Deployment Guide

## 1. Windows Native Local Mode (`DATA_SOURCE=local`, Verified Running)

No Docker, WSL, or Grafana required:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/run_local.ps1
powershell -ExecutionPolicy Bypass -File scripts/health_check.ps1
```

Stop all local processes:
```powershell
powershell -ExecutionPolicy Bypass -File scripts/stop_local.ps1
```

See [LOCAL_MODE.md](LOCAL_MODE.md) for full details.

## 2. Local Containerized LGTM Mode (`DATA_SOURCE=lgtm`)

Requires Docker Engine / Docker Desktop (on Windows, WSL 2 via `wsl --install` as Administrator):

```bash
cp .env.example .env
# Ensure DATA_SOURCE=lgtm and DATABASE_URL=postgresql+psycopg://sentra:sentra_dev_password@postgres:5432/sentra
docker compose -f infra/docker-compose.yml --env-file .env up -d --build
```

Access:
- Dashboard: `http://localhost:5173`
- Grafana LGTM: `http://localhost:3000` (`admin`/`admin`, anonymous Admin enabled)
- Backend API: `http://localhost:8000/docs`

## 3. CI/CD & Cloud Targets (AWS EC2 / GCP GKE)

- **GitHub Actions ([.github/workflows/ci-cd.yml](.github/workflows/ci-cd.yml)):**
  - Runs `ruff`, `pytest` per service, and `dashboard` `npm run build` on every push/PR.
  - Builds and pushes multi-service images to `ghcr.io`.
  - Conditional deployment behind workflow variables/inputs (`DEPLOY_TARGET=ec2` via SSH + Docker Compose; `DEPLOY_TARGET=gcp` via `google-github-actions/auth` + `kubectl apply -f infra/k8s/`).
  - Posts `{commit_sha, timestamp, service, author}` to `POST $SENTRA_BACKEND_URL/api/deployments` for automated bad-deploy RCA correlation.
- **Terraform Templates:**
  - AWS EC2 Ubuntu + Docker Compose host: [infra/terraform/aws/main.tf](infra/terraform/aws/main.tf)
  - GCP GKE cluster: [infra/terraform/gcp/main.tf](infra/terraform/gcp/main.tf)
- **Kubernetes & Ansible:**
  - Manifests: [infra/k8s/demo-app.yaml](infra/k8s/demo-app.yaml), [infra/k8s/platform.yaml](infra/k8s/platform.yaml)
  - Playbooks (Linux container execution): [infra/ansible/playbooks/](infra/ansible/playbooks/clear_cache.yml)

> **Honest Note:** CI/CD workflows, Compose config, Kubernetes YAML, and Terraform configs are included and syntax-validated, while live AWS/GCP provisioning and multi-container Docker Compose execution were not executed on this host because Docker Desktop/WSL and cloud credentials are not configured here.
