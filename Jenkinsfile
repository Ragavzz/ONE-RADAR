pipeline {
    agent any
    environment {
        DOCKER_BUILDKIT = '1'
       
        // ── Credentials IDs ─────────────────────────────────────────────────
        VM_SSH_CRED_ID = "one-radar-ssh"       // Jenkins SSH key credential ID
        VM_SUDO_CRED_ID = "vm-sudo-password"    // Secret Text credential (sudo password)
        GITHUB_CRED_ID = "github-cred"      // Jenkins GitHub credential ID
        DOCKERHUB_CRED_ID = "dockerhub-creds" // Jenkins Docker Hub credential ID
        ENV_FILE_CRED_ID = "oneradar-env"      // Jenkins Secret File credential ID (.env)
        
        // ── Docker Image Names ──────────────────────────────────────────────
        BACKEND_IMAGE = "casdevops/oneradar-backend"
        FRONTEND_IMAGE = "casdevops/oneradar-frontend"
        
        // ── VM Deployment Target ────────────────────────────────────────────
        VM_USER = "cubeaisolutions"
        VM_HOST = "192.168.1.55"                   // Proxmox VM internal IP address
        VM_APP_DIR = "/home/cubeaisolutions/one-radar"
        
        // ── Git Configuration ───────────────────────────────────────────────
        GIT_BRANCH = "deploy"
        GIT_URL = "https://github.com/cubeaisolutionstech/One-Radar.git"
        
        // ── Source Directories ──────────────────────────────────────────────
        BACKEND_DIR = "backend"
        FRONTEND_DIR = "frontend"

        // ── Smoke Test: Container Names ─────────────────────────────────────
        // Exactly matches container_name directives in deploy/docker-compose.yml
        BACKEND_CONTAINER = "oneradar_backend"
        FRONTEND_CONTAINER = "oneradar_frontend"
        PROXY_CONTAINER = "oneradar_caddy"
        TUNNEL_CONTAINER = "oneradar_tunnel"
    }
    
    options {
        timestamps()
        timeout(time: 30, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '10'))
        disableConcurrentBuilds()   // Prevent overlapping deployments
    }
    
    stages {
        // ── 1. Verify SSH to VM ─────────────────────────────────────────────
        stage('🔌 Verify VM SSH Connection') {
            steps {
                echo '🔌 Testing SSH connection to Proxmox VM...'
                withCredentials([sshUserPrivateKey(
                    credentialsId: "${VM_SSH_CRED_ID}",
                    keyFileVariable: 'SSH_KEY'
                )]) {
                    sh '''
                        ssh -o StrictHostKeyChecking=no -o ConnectTimeout=20 -i "$SSH_KEY" \
                            ${VM_USER}@${VM_HOST} 'echo "🔑 SSH OK — $(hostname)"'
                    '''
                }
                echo '✅ SSH connection verified.'
            }
        }
        
        // ── 1.5. Ensure Docker & Docker Compose on VM ──────────────────────
        stage('🛠️ Ensure Docker on VM') {
            steps {
                echo '🛠️ Checking and installing Docker & Docker Compose on VM if missing...'
                withCredentials([
                    sshUserPrivateKey(credentialsId: "${VM_SSH_CRED_ID}", keyFileVariable: 'SSH_KEY'),
                    string(credentialsId: "${VM_SUDO_CRED_ID}", variable: 'SUDO_PASS')
                ]) {
                    sh '''
                        ssh -o StrictHostKeyChecking=no -i "$SSH_KEY" ${VM_USER}@${VM_HOST} "SUDO_PASS='${SUDO_PASS}' bash -s" << 'REMOTE_SCRIPT'
set -e

echo '🔍 Checking Docker installation...'
if ! command -v docker >/dev/null 2>&1; then
    echo '🐳 Docker not found. Installing via official get.docker.com script...'
    echo "$SUDO_PASS" | sudo -S rm -f /etc/apt/sources.list.d/docker.list || true
    curl -fsSL https://get.docker.com -o get-docker.sh
    echo "$SUDO_PASS" | sudo -S sh get-docker.sh
    rm -f get-docker.sh
    echo "$SUDO_PASS" | sudo -S systemctl enable --now docker
    echo '✅ Docker installed successfully.'
else
    echo "🐳 Docker is already installed: $(docker --version)"
fi

if ! docker compose version >/dev/null 2>&1; then
    echo '📦 Installing Docker Compose plugin...'
    echo "$SUDO_PASS" | sudo -S apt-get update -y
    echo "$SUDO_PASS" | sudo -S apt-get install -y docker-compose-plugin
    echo '✅ Docker Compose plugin installed.'
else
    echo "🐳 Docker Compose is already installed: $(docker compose version)"
fi

TARGET_USER=$(whoami)
if ! id -nG "$TARGET_USER" | grep -qw docker; then
    echo "👤 Adding user '$TARGET_USER' to docker group..."
    echo "$SUDO_PASS" | sudo -S usermod -aG docker "$TARGET_USER"
    echo '⚠️ Added user to docker group.'
fi

echo '🔬 Final verification:'
docker --version && echo '✅ Docker OK'
docker compose version && echo '✅ Docker Compose OK'
REMOTE_SCRIPT
                    '''
                }
                echo '✅ Docker & Docker Compose are ready on the VM.'
            }
        }
        
        // ── 2. Checkout Source Code ─────────────────────────────────────────
        stage('📥 Checkout Code') {
            steps {
                echo '📥 Fetching source code...'
                git branch: "${GIT_BRANCH}",
                    url: "${GIT_URL}",
                    credentialsId: "${GITHUB_CRED_ID}"
                echo "✅ Checked out branch '${GIT_BRANCH}' from ${GIT_URL}"
            }
        }

        // ── 2.5 NFR-10 Release Quality Gate ────────────────────────────────
        stage('🧪 NFR-10 Quality Gate (Desktop & Phone Viewports)') {
            steps {
                echo '🧪 Running NFR-10 automated pre-release quality checks...'
                dir("${FRONTEND_DIR}") {
                    sh '''
                        echo "📦 Installing frontend dependencies for quality gate..."
                        npm ci --no-audit --no-fund || npm install --no-audit --no-fund
                        echo "🚀 Running NFR-10 viewport and button interaction audit..."
                        node scripts/release-check-nfr10.mjs
                    '''
                }
                echo '✅ NFR-10 Quality Gate passed: 0 script errors across all views and buttons.'
            }
        }
        
        // ── 3. Build & Push Backend ─────────────────────────────────────────
        stage('🔨 Build & Push Backend Image') {
            steps {
                echo '🔨 Building backend Docker image...'
                sh "docker build --no-cache -f backend/Dockerfile -t ${BACKEND_IMAGE}:latest ."
                echo '📦 Backend image built. Logging in to Docker Hub...'
                withCredentials([usernamePassword(
                    credentialsId: "${DOCKERHUB_CRED_ID}",
                    usernameVariable: 'DOCKERHUB_USER',
                    passwordVariable: 'DOCKERHUB_PASSWORD'
                )]) {
                    sh """
                        echo \$DOCKERHUB_PASSWORD | docker login -u \$DOCKERHUB_USER --password-stdin
                        echo '⬆️ Pushing backend image to Docker Hub...'
                        docker push ${BACKEND_IMAGE}:latest
                    """
                }
                echo "✅ Backend image pushed: ${BACKEND_IMAGE}:latest"
            }
        }
        
        // ── 4. Build & Push Frontend ────────────────────────────────────────
        stage('🎨 Build & Push Frontend Image') {
            steps {
                echo '🎨 Building frontend Docker image...'
                dir("${FRONTEND_DIR}") {
                    sh "docker build --no-cache -f Dockerfile -t ${FRONTEND_IMAGE}:latest ."
                }
                echo '📦 Frontend image built. Logging in to Docker Hub...'
                withCredentials([usernamePassword(
                    credentialsId: "${DOCKERHUB_CRED_ID}",
                    usernameVariable: 'DOCKERHUB_USER',
                    passwordVariable: 'DOCKERHUB_PASSWORD'
                )]) {
                    sh """
                        echo \$DOCKERHUB_PASSWORD | docker login -u \$DOCKERHUB_USER --password-stdin
                        echo '⬆️ Pushing frontend image to Docker Hub...'
                        docker push ${FRONTEND_IMAGE}:latest
                    """
                }
                echo "✅ Frontend image pushed: ${FRONTEND_IMAGE}:latest"
            }
        }
        
        // ── 6. Sync Files + Inject .env to VM ──────────────────────────────
        stage('📁 Copy Config to VM') {
            steps {
                echo '📁 Copying project files to VM...'
                withCredentials([
                    sshUserPrivateKey(credentialsId: "${VM_SSH_CRED_ID}", keyFileVariable: 'SSH_KEY'),
                    file(credentialsId: "${ENV_FILE_CRED_ID}", variable: 'SECRET_ENV_FILE')
                ]) {
                    sh '''
                        echo "📂 Ensuring destination directory exists on VM..."
                        ssh -o StrictHostKeyChecking=no -i "$SSH_KEY" \
                            ${VM_USER}@${VM_HOST} "mkdir -p ${VM_APP_DIR}/deploy"
                        echo "🔄 Syncing deploy directory via rsync (excluding .env)..."
                        rsync -avz --delete \
                            -e "ssh -o StrictHostKeyChecking=no -i \\"$SSH_KEY\\"" \\
                            --exclude='.git' \
                            --exclude='.env' \
                            --exclude='*.log' \
                            ./deploy/ ${VM_USER}@${VM_HOST}:${VM_APP_DIR}/deploy/
                        echo "🔐 Securely copying the .env secret file to the VM..."
                        scp -o StrictHostKeyChecking=no -i "$SSH_KEY" \
                            "$SECRET_ENV_FILE" ${VM_USER}@${VM_HOST}:${VM_APP_DIR}/.env
                        scp -o StrictHostKeyChecking=no -i "$SSH_KEY" \
                            "$SECRET_ENV_FILE" ${VM_USER}@${VM_HOST}:${VM_APP_DIR}/deploy/.env
                        echo "🔒 Locking down .env permissions (chmod 600)..."
                        ssh -o StrictHostKeyChecking=no -i "$SSH_KEY" \
                            ${VM_USER}@${VM_HOST} "chmod 600 ${VM_APP_DIR}/.env ${VM_APP_DIR}/deploy/.env"
                    '''
                }
                echo '✅ Project files and .env synced to VM.'
            }
        }
        
        // ── 7. Pull Images & Deploy on VM ───────────────────────────────────
        stage('🚀 Deploy to Proxmox VM') {
            steps {
                echo '🚀 Deploying application on VM...'
                withCredentials([
                    sshUserPrivateKey(credentialsId: "${VM_SSH_CRED_ID}", keyFileVariable: 'SSH_KEY'),
                    usernamePassword(credentialsId: "${DOCKERHUB_CRED_ID}",
                                    usernameVariable: 'DOCKERHUB_USER',
                                    passwordVariable: 'DOCKERHUB_PASSWORD')
                ]) {
                    sh '''
                        ssh -o StrictHostKeyChecking=no -i "$SSH_KEY" ${VM_USER}@${VM_HOST} "VM_APP_DIR='${VM_APP_DIR}' DOCKERHUB_USER='${DOCKERHUB_USER}' DOCKERHUB_PASSWORD='${DOCKERHUB_PASSWORD}' BACKEND_IMAGE='${BACKEND_IMAGE}' FRONTEND_IMAGE='${FRONTEND_IMAGE}' BACKEND_CONTAINER='${BACKEND_CONTAINER}' bash -s" << 'REMOTE_SCRIPT'
                            set -e

                            # ── Sanity Checks ─────────────────────────────────────────────────
                            echo "🔍 Running pre-deployment sanity checks..."

                            if [ ! -f "${VM_APP_DIR}/.env" ]; then
                                echo "❌ FATAL: .env file not found at ${VM_APP_DIR}/.env — aborting deployment." >&2
                                exit 1
                            fi

                            if [ ! -f "${VM_APP_DIR}/deploy/docker-compose.yml" ]; then
                                echo "❌ FATAL: docker-compose.yml not found at ${VM_APP_DIR}/deploy/docker-compose.yml — aborting." >&2
                                exit 1
                            fi

                            echo "✅ Pre-flight checks passed."

                            # ── Docker Hub Login ──────────────────────────────────────────────
                            echo "🔑 Authenticating with Docker Hub on VM..."
                            echo "${DOCKERHUB_PASSWORD}" | docker login -u "${DOCKERHUB_USER}" --password-stdin
                            echo "✅ Docker Hub login successful."

                            # ── Pull Latest Images ────────────────────────────────────────────
                            echo "⬇️ Pulling latest images from Docker Hub..."
                            docker pull ${BACKEND_IMAGE}:latest
                            docker pull ${FRONTEND_IMAGE}:latest
                            echo "✅ Images pulled successfully."

                            # ── Navigate to deploy directory ──────────────────────────────────
                            cd "${VM_APP_DIR}/deploy"

                            # ── Ensure .env has Linux line endings (prevent \r in passwords/urls)
                            sed -i 's/\r$//' "${VM_APP_DIR}/.env" || true
                            sed -i 's/\r$//' "${VM_APP_DIR}/deploy/.env" || true

                            # ── Stop Existing Containers ──────────────────────────────────────
                            echo "🛑 Stopping existing containers gracefully..."
                            docker compose --env-file "${VM_APP_DIR}/deploy/.env" down --timeout 30 2>/dev/null || \
                            docker-compose --env-file "${VM_APP_DIR}/deploy/.env" down --timeout 30 2>/dev/null || true

                            # ── Start Updated Containers ──────────────────────────────────────
                            echo "▶️ Starting containers with latest images..."
                            if docker compose version >/dev/null 2>&1; then
                                COMPOSE_CMD="docker compose"
                            else
                                COMPOSE_CMD="docker-compose"
                            fi

                            if ! $COMPOSE_CMD --env-file "${VM_APP_DIR}/deploy/.env" up -d --force-recreate --remove-orphans; then
                                echo "❌ FATAL: Container startup failed. Dumping backend logs..." >&2
                                docker logs --tail 100 ${BACKEND_CONTAINER} 2>&1 || true
                                exit 1
                            fi

                            echo "⏳ Waiting 15 seconds for services to initialize..."
                            sleep 15

                            # ── Post-Deploy Status ────────────────────────────────────────────
                            echo "📋 Container status after deployment:"
                            docker compose --env-file "${VM_APP_DIR}/deploy/.env" ps 2>/dev/null || \
                            docker-compose --env-file "${VM_APP_DIR}/deploy/.env" ps 2>/dev/null || true

                            # ── Logout from Docker Hub on VM ─────────────────────────────────
                            echo "🔐 Logging out of Docker Hub on VM..."
                            docker logout

                            # ── Cleanup Old Images ────────────────────────────────────────────
                            echo "🧹 Pruning dangling images older than 12 hours..."
                            docker image prune -af --filter "until=12h" || true

                            echo "✅ Deployment completed successfully."
REMOTE_SCRIPT
                    '''
                }
                echo '✅ Deployment to VM completed.'
            }
        }
        
        // ── 8. Post-Deploy Smoke Test ───────────────────────────────────────
        stage('🩺 Post-Deploy Smoke Test') {
            steps {
                echo '🩺 Running smoke test via SSH...'
                withCredentials([sshUserPrivateKey(
                    credentialsId: "${VM_SSH_CRED_ID}",
                    keyFileVariable: 'SSH_KEY'
                )]) {
                    sh '''
                        ssh -o StrictHostKeyChecking=no -i "$SSH_KEY" ${VM_USER}@${VM_HOST} 'bash -s' \
                            "${VM_APP_DIR}/deploy" "${BACKEND_CONTAINER}" "${FRONTEND_CONTAINER}" "${PROXY_CONTAINER}" "${TUNNEL_CONTAINER}" << 'EOF'
                            DEPLOY_DIR="$1"
                            BACKEND_CONTAINER="$2"
                            FRONTEND_CONTAINER="$3"
                            PROXY_CONTAINER="$4"
                            TUNNEL_CONTAINER="$5"

                            cd "$DEPLOY_DIR"
                            echo '--- Container Status ---'
                            (docker compose ps || docker-compose ps)

                            FAILED=0

                            check_container() {
                                local NAME="$1"
                                local LABEL="$2"
                                if [ -z "$NAME" ]; then
                                    return 0
                                fi
                                STATUS=$(docker inspect --format='{{.State.Status}}' "$NAME" 2>/dev/null || echo 'missing')
                                HEALTH=$(docker inspect --format='{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$NAME" 2>/dev/null || echo 'none')
                                echo "$LABEL ($NAME): Status=$STATUS | Health=$HEALTH"
                                if [ "$STATUS" != 'running' ]; then
                                    echo "❌ $LABEL container is not running!"
                                    docker logs --tail 50 "$NAME" 2>/dev/null || echo "(no logs available — container missing)"
                                    FAILED=1
                                elif [ "$HEALTH" = 'unhealthy' ]; then
                                    echo "❌ $LABEL container is unhealthy!"
                                    docker logs --tail 50 "$NAME" 2>/dev/null || true
                                    FAILED=1
                                fi
                            }

                            check_container "$BACKEND_CONTAINER" "Backend"
                            check_container "$FRONTEND_CONTAINER" "Frontend"
                            check_container "$PROXY_CONTAINER" "Caddy Proxy"
                            check_container "$TUNNEL_CONTAINER" "Cloudflare Tunnel"

                            if [ "$FAILED" -eq 1 ]; then
                                echo '❌ Smoke test failed — one or more critical containers are not running or healthy.'
                                exit 1
                            fi

                            echo '✅ All critical services are running and healthy.'
EOF
                    '''
                }
                echo '✅ Smoke test passed.'
            }
        }
    }
    
    post {
        always {
            echo '🧹 Cleaning up Jenkins workspace...'
            // Remove dangling Docker images on the Jenkins agent
            sh 'docker image prune -f || true'
            cleanWs()
        }
        success {
            echo """
            ╔══════════════════════════════════════╗
            ║  ✅ Project Deployment SUCCESSFUL! 🎉  ║
            ║  Build: #${BUILD_NUMBER}             ║
            ║  Branch: ${GIT_BRANCH}               ║
            ╚══════════════════════════════════════╝
            """
        }
        failure {
            echo """
            ╔══════════════════════════════════════╗
            ║  ❌ Project Deployment FAILED! 🔥      ║
            ║  Build: #${BUILD_NUMBER}             ║
            ║  Check logs above for details.       ║
            ╚══════════════════════════════════════╝
            """
        }
    }
}

