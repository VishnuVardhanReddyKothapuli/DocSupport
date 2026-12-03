# AWS Production Deployment Guide — DocSupport

This guide provides step-by-step instructions to deploy **DocSupport** to AWS using **Amazon ECS (Fargate)**, **Amazon ECR**, **Amazon RDS (PostgreSQL 16 + `pgvector`)**, **Amazon ElastiCache (Redis 7)**, **Amazon S3**, **Amazon CloudFront**, **AWS Secrets Manager**, and **GitHub Actions (OIDC)**.

---

## 1. Architecture Overview

```mermaid
flowchart LR
    User["User Browser (HTTPS)"] --> CF["CloudFront CDN + ACM"]
    CF --> S3FE["S3 Bucket (Private Frontend SPA)"]
    User --> ALB["Application Load Balancer (HTTPS/ACM)"]
    ALB --> API["ECS Fargate: docsupport-api (Port 8000)"]
    API --> RDS["Amazon RDS PostgreSQL 16 + pgvector"]
    API --> Redis["ElastiCache Redis 7 (noeviction)"]
    API --> S3UP["S3 Bucket (Private PDF Uploads, AES256)"]
    Redis --> Worker["ECS Fargate: docsupport-worker (Celery)"]
    Worker --> RDS
    Worker --> S3UP
    API --> Secrets["AWS Secrets Manager"]
    Worker --> Secrets
    API --> CW["Amazon CloudWatch Logs"]
    Worker --> CW
```

**Why this architecture?**
- **ECS Fargate + ALB:** DocSupport loads PyTorch + `BAAI/bge-base-en-v1.5` (~1.0–1.5 GB RSS) and runs long-lived Git clones, web scraping, and Celery workers—workloads unsuitable for AWS Lambda. Fargate eliminates EC2 OS patching while supporting independent API and worker scaling.
- **S3 + CloudFront (Frontend):** Lowest-cost, globally cached, HTTPS-native hosting for the React/Vite static SPA with OAC private bucket access.
- **RDS PostgreSQL 16 + `pgvector`:** Durable, encrypted relational + HNSW vector storage in private subnets with automated backups.
- **S3 Uploads Bucket:** Prevents passing up to 25 MB PDF payloads through Redis; API uploads privately (`AES256`) and Celery downloads by `s3_key`.

---

## 2. AWS Prerequisites

1. **AWS Account** with permissions to create VPC, ECS, ECR, RDS, ElastiCache, S3, CloudFront, IAM, Secrets Manager, CloudWatch, and ALB resources.
2. **CLI & Tooling Installed Locally:**
   - [AWS CLI v2](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) (`aws configure`)
   - [Terraform >= 1.6](https://developer.hashicorp.com/terraform/downloads)
   - [Docker](https://docs.docker.com/get-docker/)
   - [Node.js 20+](https://nodejs.org/)
3. **Domain & Certificate (Optional for Custom Domain):** A Route 53 hosted zone and an **AWS Certificate Manager (ACM)** certificate in your target region (`us-east-1` for CloudFront and your deployment region for ALB).
4. **External Service Keys:** `GEMINI_API_KEY` (and/or `GROQ_API_KEY`), `CLERK_SECRET_KEY`, `VITE_CLERK_PUBLISHABLE_KEY`, and optionally Langfuse keys.

---

## 3. AWS Resource Setup (Terraform IaC)

All core AWS infrastructure is defined in [`infra/terraform/`](infra/terraform/main.tf).

```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars with your aws_region, github_repo, and cors_origins

terraform init
terraform plan
terraform apply
```

Record the Terraform outputs (`ecr_backend_repository_url`, `alb_dns_name`, `cloudfront_domain_name`, `cloudfront_distribution_id`, `uploads_s3_bucket`, `frontend_s3_bucket`, `rds_endpoint`, `secrets_manager_arn`, `ecs_cluster_name`, `github_deploy_role_arn`).

---

## 4. Environment Variables & Secrets Manager

### Secrets Manager Configuration
Populate your real API keys in AWS Secrets Manager (replacing placeholders created by Terraform):

```bash
aws secretsmanager put-secret-value \
  --secret-id docsupport-production-secrets \
  --secret-string '{
    "DATABASE_URL": "postgresql+asyncpg://docsupport_admin:<DB_PASSWORD>@<RDS_ENDPOINT>/docsupport",
    "SYNC_DATABASE_URL": "postgresql+psycopg2://docsupport_admin:<DB_PASSWORD>@<RDS_ENDPOINT>/docsupport",
    "REDIS_URL": "redis://<REDIS_ENDPOINT>:6379/0",
    "GEMINI_API_KEY": "<YOUR_GEMINI_API_KEY>",
    "GROQ_API_KEY": "<YOUR_GROQ_API_KEY>",
    "CLERK_SECRET_KEY": "<YOUR_CLERK_SECRET_KEY>"
  }'
```

### Complete Production Environment Variable Reference

| Variable | Description | Required | Example |
|---|---|---|---|
| `ENVIRONMENT` | Runtime environment (`production`) | Yes | `production` |
| `DEBUG` | Enable debug logging (`false` in prod) | Yes | `false` |
| `ALLOW_DEMO_AUTH` | Must be `false` in production | Yes | `false` |
| `USE_CELERY` | Dispatch ingestion via Redis + Celery | Yes | `true` |
| `LOG_FORMAT` | `json` for CloudWatch Logs Insights | Yes | `json` |
| `PORT` | Backend listening port | Yes | `8000` |
| `DATABASE_URL` | Async PostgreSQL connection string | Yes | `postgresql+asyncpg://user:pass@rds:5432/docsupport` |
| `SYNC_DATABASE_URL` | Sync PostgreSQL string for Celery/Alembic | Yes | `postgresql+psycopg2://user:pass@rds:5432/docsupport` |
| `REDIS_URL` | ElastiCache Redis broker URL | Yes | `redis://redis-host:6379/0` |
| `AWS_REGION` | AWS region for S3 client | Yes | `us-east-1` |
| `S3_BUCKET_NAME` | Private S3 bucket for PDF uploads | Yes (ECS) | `docsupport-production-uploads-123456789012` |
| `CORS_ORIGINS` | Allowed frontend origins (no `*`) | Yes | `https://d1234.cloudfront.net` |
| `GEMINI_API_KEY` | Google Gemini API key | Yes* | `AIza...` (*or `GROQ_API_KEY`) |
| `GEMINI_MODEL` | Primary Gemini model | Yes | `gemini-4-hydrogen` |
| `GEMINI_FALLBACK_MODEL` | Fallback Gemini model | Yes | `gemini-3.5-flash-lite` |
| `GROQ_API_KEY` | Groq API key (failover/primary) | Optional | `gsk_...` |
| `CLERK_SECRET_KEY` | Clerk Backend secret key | Yes | `sk_live_...` |
| `CLERK_JWKS_URL` | Clerk JWKS endpoint | Yes | `https://<your-clerk-domain>/.well-known/jwks.json` |
| `VITE_API_URL` | Backend URL baked into frontend build | Yes | `https://api.yourdomain.com` |
| `VITE_CLERK_PUBLISHABLE_KEY` | Clerk publishable key baked into frontend | Yes | `pk_live_...` |

---

## 5. Database Setup & Migrations

1. **Enable `pgvector` & Run Alembic Migrations:**
   Run a one-off ECS task (or connect via bastion/VPN to the private RDS endpoint) to initialize `pgvector` and apply migrations:
   ```bash
   # From a host with VPC access to RDS:
   cd backend
   export SYNC_DATABASE_URL="postgresql+psycopg2://docsupport_admin:<DB_PASSWORD>@<RDS_ENDPOINT>/docsupport"
   export DATABASE_URL="postgresql+asyncpg://docsupport_admin:<DB_PASSWORD>@<RDS_ENDPOINT>/docsupport"
   alembic upgrade head
   ```
   *(On first API boot, `init_db()` also ensures `CREATE EXTENSION IF NOT EXISTS vector;` and the HNSW index exist.)*
2. **Migrating Existing Data:**
   ```bash
   # Export from source (e.g. local or Supabase)
   pg_dump "$SOURCE_DB_URL" --data-only --no-owner --no-privileges -t documents -t document_chunks > data_dump.sql
   # Import into RDS after running `alembic upgrade head`
   psql "$TARGET_RDS_URL" -f data_dump.sql
   ```
3. **Backups & Recovery:** Automated 7-day RDS snapshots are enabled in Terraform (`backup_retention_period = 7`). Restore via RDS Point-in-Time Recovery (PITR) or snapshot restore in the AWS Console.

---

## 6. Docker Build and Deployment

### Backend & Worker (ECR -> ECS Fargate)
```bash
AWS_REGION=us-east-1
AWS_ACCOUNT_ID=<YOUR_AWS_ACCOUNT_ID>
ECR_URL=$AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com/docsupport-production-backend

# 1. Authenticate Docker to ECR
aws ecr get-login-password --region $AWS_REGION | \
  docker login --username AWS --password-stdin $AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com

# 2. Build & push backend image (non-root appuser, CPU PyTorch, pre-cached BGE-base)
docker build -t $ECR_URL:latest ./backend
docker push $ECR_URL:latest

# 3. Deploy rolling update to ECS
aws ecs update-service --cluster docsupport-production-cluster --service docsupport-production-api --force-new-deployment
aws ecs update-service --cluster docsupport-production-cluster --service docsupport-production-worker --force-new-deployment
```

### Frontend (S3 + CloudFront)
```bash
cd frontend
npm ci
VITE_API_URL=https://<YOUR_ALB_OR_API_DOMAIN> \
VITE_CLERK_PUBLISHABLE_KEY=pk_live_<YOUR_KEY> \
npm run build

aws s3 sync dist/ s3://<FRONTEND_S3_BUCKET>/ --delete
aws cloudfront create-invalidation --distribution-id <CLOUDFRONT_DISTRIBUTION_ID> --paths "/*"
```

---

## 7. Domain and HTTPS

1. Request an **ACM Certificate** in `us-east-1` (for CloudFront) and in your ECS region (for ALB).
2. Add DNS `CNAME` validation records in **Route 53**.
3. Pass `acm_certificate_arn` in `terraform.tfvars` and re-run `terraform apply` so the ALB redirects HTTP `:80` to HTTPS `:443`.
4. Point `api.yourdomain.com` (`ALIAS` record) to the ALB DNS name and `app.yourdomain.com` (`ALIAS` record) to the CloudFront distribution.
5. Set `CORS_ORIGINS=https://app.yourdomain.com` and rebuild the frontend with `VITE_API_URL=https://api.yourdomain.com`.

---

## 8. CI/CD Deployment (GitHub Actions + OIDC)

Workflows are configured in [`.github/workflows/ci.yml`](.github/workflows/ci.yml) and [`.github/workflows/deploy-aws.yml`](.github/workflows/deploy-aws.yml).

Configure these in **GitHub Repository Settings -> Secrets and variables -> Actions**:
- **Secret:** `AWS_DEPLOY_ROLE_ARN` (from Terraform output `github_deploy_role_arn`)
- **Variables:** `AWS_REGION`, `ECR_BACKEND_REPO`, `ECS_CLUSTER`, `ECS_API_SERVICE`, `ECS_WORKER_SERVICE`, `FRONTEND_S3_BUCKET`, `CLOUDFRONT_DISTRIBUTION_ID`, `VITE_API_URL`, `VITE_CLERK_PUBLISHABLE_KEY`
- **Environment Protection:** Create a GitHub Environment named `production` with required reviewers so deployments require manual approval after tests pass.

---

## 9. Post-Deployment Verification Checklist

- [ ] **Website Accessibility:** Open `https://<CLOUDFRONT_OR_CUSTOM_DOMAIN>` and verify no console/CORS errors.
- [ ] **Backend Health & Readiness:**
  ```bash
  curl -f https://<API_DOMAIN>/api/health
  curl -f https://<API_DOMAIN>/api/ready
  ```
- [ ] **Auth:** Sign in via Clerk and verify unauthenticated `GET /api/documents` returns `401`.
- [ ] **All 5 Source Types:** Test uploading a PDF (verify object appears in S3 `uploads/`), ingesting a Text note, a Website URL, a YouTube URL, and a Git repository.
- [ ] **RAG Query & Citations:** Query each ingested source and verify grounded answers with verbatim citations (`[1]`).
- [ ] **CloudWatch Logs:** Confirm JSON logs appear in `/ecs/docsupport-production` without secrets or document bodies.

---

## 10. Troubleshooting

| Symptom | Likely Cause | Resolution |
|---|---|---|
| ECS task fails health check (`exit 137`) | Task memory < 2048 MiB for PyTorch + BGE-base | Ensure `api_memory = 2048` and `worker_memory = 2048` in `terraform.tfvars` |
| `/api/ready` returns `503` | Security Group or wrong RDS URL/password | Verify `ecs_tasks` SG is allowed on port `5432` in `rds` SG and check Secrets Manager |
| `403 AccessDenied` on PDF upload | Task Role missing S3 permissions | Confirm `ecs_task_role` has `s3:PutObject`, `s3:GetObject`, `s3:DeleteObject` on `uploads/*` |
| CORS errors in browser | `CORS_ORIGINS` missing CloudFront/custom domain | Set exact `https://...` origin in `CORS_ORIGINS` (no trailing slash) |
| ECR `denied: Your authorization token has expired` | Stale Docker login | Re-run `aws ecr get-login-password ... | docker login ...` |
| Gemini API errors (`401`/`429`) | Invalid key or quota exceeded | Check `GEMINI_API_KEY` in Secrets Manager; failover to Groq triggers automatically if `GROQ_API_KEY` is set |
| Ingestion stuck in `PENDING` | Worker not running or Redis eviction | Verify `docsupport-production-worker` is running and ElastiCache uses `maxmemory-policy = noeviction` |

---

## 11. Updating the Application

1. Push changes to `main` (CI runs `pytest` + `tsc` + `vite build`).
2. If DB schema changed, run `alembic upgrade head` **before** updating ECS tasks.
3. Trigger the **Deploy to AWS** GitHub Action (or push a new `:sha` image tag to ECR and run `aws ecs update-service --force-new-deployment`). ECS rolling deployments keep the old task healthy until the new task passes `/api/ready`.

---

## 12. Rollback and Cleanup

- **Application Rollback:** Redeploy the previous immutable `:sha` image tag in the ECS task definition and update the service, or re-run `aws s3 sync` from the previous frontend build artifact. If a migration must be reversed, run `alembic downgrade -1` carefully.
- **Preserving Persistent Data:** Before running `terraform destroy`, **back up or retain** the RDS DB (`skip_final_snapshot = false` is set) and the `uploads` S3 bucket (empty buckets only if you intend to delete user PDFs).
- **Safe Cleanup:**
  ```bash
  # Remove compute/networking while keeping final RDS snapshot
  cd infra/terraform
  terraform destroy
  ```
  *Note: Final RDS snapshots, ECR images, and S3 buckets (if retained) incur minimal storage charges until manually deleted.*
