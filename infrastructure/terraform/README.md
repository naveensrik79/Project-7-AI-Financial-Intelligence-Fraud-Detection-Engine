## FinShield Multi-Cloud Terraform

This directory contains Terraform starters for:

- `aws/` (ECS + RDS + ElastiCache baseline)
- `gcp/` (Cloud Run + Cloud SQL + Memorystore baseline)
- `openshift/` (namespace + image stream + app config baseline)

Use these stacks as the deployment baseline for the same containerized app topology:

- `frontend` (Next.js)
- `backend-api` (FastAPI)
- `backend-worker` (Celery)
- `backend-stream` (stream consumer)

### 1) Build images once

From repo root:

```bash
docker build -t finshield-backend:latest ./backend
docker build -t finshield-frontend:latest ./frontend
```

### 2) Pick provider stack

#### AWS

```bash
cd infrastructure/terraform/aws
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform plan
terraform apply
```

#### GCP

```bash
cd infrastructure/terraform/gcp
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform plan
terraform apply
```

#### OpenShift

```bash
cd infrastructure/terraform/openshift
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform plan
terraform apply
```

### 3) Apply app runtime env

All stacks expose outputs for:

- registry/repository targets
- runtime endpoints
- DB/Redis connection coordinates

Populate runtime secrets through each platform's secret manager:

- AWS Secrets Manager / SSM
- GCP Secret Manager
- OpenShift Secrets

### 4) ML pipeline integration

Use existing repo scripts:

- `backend/scripts/train_models.py` (or equivalent repo training entrypoint)
- `backend/scripts/migrate.py`
- `backend/seed.py`

Recommended deployment order:

1. Provision infra (`terraform apply`)
2. Push backend/frontend images
3. Run DB migration
4. Seed baseline data
5. Trigger ML training pipeline
6. Promote model version
7. Deploy/rollout app services
