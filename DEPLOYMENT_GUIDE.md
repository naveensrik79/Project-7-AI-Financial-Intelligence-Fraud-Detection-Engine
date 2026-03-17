# Enterprise Cloud Deployment Guide
This document details how to deploy the exact FinShield AI Docker images to AWS, Azure, or OpenShift.

## Prerequisites
1. Ensure the `Dockerfile` inside `/frontend` and `/backend` are present.
2. Build the Docker images locally or through your CI/CD pipeline:
```bash
docker build -t finshield-frontend:latest ./frontend
docker build -t finshield-backend:latest ./backend
```

---

## 🌍 Configuration Management (Multi-Environment)
The FinShield AI ecosystem securely isolates configurations across 5 independent deployment stages: `Dev`, `QA`, `UAT`, `Production`, and `DR` (Disaster Recovery).

A native central `config/` directory stores structured `.env` templates detailing regional database endpoints, SMTP relays, and resilient Frontend URI mappings.

### Utilizing Environment Files
Before running the deployment commands below, always specify the appropriate `.env` pipeline configuration for your target region:
- **Development**: `--env-file ./config/.env.dev`
- **Quality Assurance**: `--env-file ./config/.env.qa`
- **Testing (UAT)**: `--env-file ./config/.env.uat`
- **Production**: `--env-file ./config/.env.production`
- **Failover / DR**: `--env-file ./config/.env.dr`

For example, when running locally or via Docker Compose:
```bash
docker-compose --env-file ./config/.env.uat up -d
```
When securely utilizing automated CI/CD pipelines (e.g. GitHub Actions, Jenkins), inject the precise file paths into the deployment steps dynamically based on your branch triggers.

---

## ☁️ Option 1: AWS (Amazon Web Services)
The simplest AWS deployment for Docker containers is **Amazon ECS (Elastic Container Service) with Fargate**. This removes the need to manage EC2 instances.

### Step-by-Step Deployment
1. **Push to Amazon ECR (Elastic Container Registry):**
   - Create two repositories in ECR: `finshield-frontend` and `finshield-backend`.
   - Authenticate Docker to your ECR registry.
   - Tag and push both images:
     ```bash
     docker tag finshield-frontend:latest <aws_account_id>.dkr.ecr.<region>.amazonaws.com/finshield-frontend:latest
     docker push <aws_account_id>.dkr.ecr.<region>.amazonaws.com/finshield-frontend:latest
     ```
2. **Setup ECS Cluster:**
   - In the AWS Management Console, navigate to **ECS**.
   - Create a new Cluster choosing the **Networking only (Fargate)** template.
3. **Create Task Definitions:**
   - Create a new Task Definition selecting "Fargate".
   - **Backend Task**: Add the backend container, allocating 1vCPU and 2GB RAM. Map port `8000`. Set the Environment Variables (`SMTP_HOST`, `SMTP_PORT`).
   - **Frontend Task**: Add the frontend container, allocating 1vCPU and 2GB RAM. Map port `3001`. Set `NEXT_PUBLIC_API_URL` to point to the backend's internal Application Load Balancer (ALB) endpoint or local IP if running in the same task map.
4. **Deploy the Services:**
   - Deploy both tasks as **ECS Services**. Attach an Application Load Balancer to the Frontend service mapping public port 80/443 to container port `3001`.

---

## ☁️ Option 2: Azure (Microsoft Cloud)
The best platform for deploying web app containers directly on Azure is **Azure App Service for Containers** or **Azure Container Apps (ACA)**. 

### Step-by-Step Deployment (Azure Container Apps)
1. **Push to Azure Container Registry (ACR):**
   - Create an ACR in the portal.
   - Login and push your images using the Azure CLI:
     ```bash
     az acr login --name <RegistryName>
     docker push <RegistryName>.azurecr.io/finshield-frontend:latest
     ```
2. **Create Azure Container Apps Environment:**
   - Navigate to Container Apps in the Azure Portal.
   - Create a new environment in your desired region.
3. **Deploy Backend App:**
   - Create a new Container App.
   - Select your ACR registry and choose the `finshield-backend` image.
   - In **Ingress**, enable "HTTP Ingress" and set the target port to `8000`. Restrict traffic to "Limited to Container Apps Environment" (Internal).
4. **Deploy Frontend App:**
   - Create another Container App for the frontend image.
   - Set Environment Variables: `NEXT_PUBLIC_API_URL={internal-url-of-backend}`
   - Enable Ingress, set the target port to `3001`, and set traffic to **"Accepting traffic from anywhere"** (Public).

---

## ☁️ Option 3: Red Hat OpenShift
OpenShift is an enterprise Kubernetes platform. The deployment utilizes standard Kubernetes Manifests (`Deployment` & `Service`).

### Step-by-Step Deployment
1. **Push Images to Registry:**
   - Ensure the built images are hosted on a registry OpenShift can access (DockerHub, Quay, or an internal registry).
2. **Deploy Backend:**
   - Apply a standard Kubernetes deployment for the backend:
     ```bash
     oc new-app --name=finshield-backend --docker-image=<your-registry>/finshield-backend:latest
     oc set env deployment/finshield-backend SMTP_HOST=127.0.0.1 SMTP_PORT=1025
     oc expose svc/finshield-backend --port=8000
     ```
3. **Deploy Frontend:**
   - Apply the frontend deployment, linking it to the backend service name:
     ```bash
     oc new-app --name=finshield-frontend --docker-image=<your-registry>/finshield-frontend:latest
     oc set env deployment/finshield-frontend NEXT_PUBLIC_API_URL=http://finshield-backend:8000
     ```
4. **Expose to Public Web:**
   - OpenShift uses "Routes" instead of standard K8s Ingress. Create a route to expose your frontend safely:
     ```bash
     oc expose svc/finshield-frontend --port=3001
     ```
   - Run `oc get routes` to get the public URL for your FinShield Dashboard.

---

## ☁️ Option 4: Google Cloud Platform (GCP)
The most efficient container deployment service on GCP is **Google Cloud Run**, delivering fully managed serverless containers.

### Step-by-Step Deployment
1. **Push to Google Artifact Registry (or Container Registry):**
   - Enable the Google Artifact Registry API.
   - Create a new Docker repository (e.g., `finshield-repo`) and configure Docker to authenticate:
     ```bash
     gcloud auth configure-docker <region>-docker.pkg.dev
     ```
   - Tag and push both images:
     ```bash
     docker tag finshield-frontend:latest <region>-docker.pkg.dev/<project_id>/finshield-repo/finshield-frontend:latest
     docker push <region>-docker.pkg.dev/<project_id>/finshield-repo/finshield-frontend:latest
     ```
2. **Deploy the Backend to Cloud Run:**
   - Execute the deploy command, mapping the required environment variables:
     ```bash
     gcloud run deploy finshield-backend \
       --image <region>-docker.pkg.dev/<project_id>/finshield-repo/finshield-backend:latest \
       --port 8000 \
       --set-env-vars SMTP_HOST=127.0.0.1,SMTP_PORT=1025 \
       --allow-unauthenticated \
       --region <region>
     ```
   - Upon completion, copy the **Service URL** provided for the Backend (e.g., `https://finshield-backend-xxx.a.run.app`).
3. **Deploy the Frontend to Cloud Run:**
   - Deploy the frontend container, passing the newly generated Backend URL to the frontend environment variables:
     ```bash
     gcloud run deploy finshield-frontend \
       --image <region>-docker.pkg.dev/<project_id>/finshield-repo/finshield-frontend:latest \
       --port 3001 \
       --set-env-vars NEXT_PUBLIC_API_URL=https://finshield-backend-xxx.a.run.app \
       --allow-unauthenticated \
       --region <region>
     ```
4. **Access the Dashboard:**
   - GCP will immediately provision an SSL certificate and provide the public HTTPS URL for your Frontend application.
