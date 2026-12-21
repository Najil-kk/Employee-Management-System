
pipeline {
    agent any

    options {
        timestamps()
        disableConcurrentBuilds()
        buildDiscarder(logRotator(numToKeepStr: '10'))
        timeout(time: 30, unit: 'MINUTES')
    }

    triggers {
        githubPush()
    }

    environment {
        IMAGE_NAME            = 'najil123/flask-mysql-notes'
        DOCKER_CREDENTIALS_ID = 'dockerhub-creds'
        IMAGE_TAG             = "${env.BUILD_NUMBER}"

        EC2_HOST       = '98.92.88.4'
        SSH_USER       = 'ubuntu'
        SSH_KEY_PATH   = '/var/lib/jenkins/.ssh/ec2-key.pem'

        BUNDLE_DIR     = 'deploy-bundle'
        REMOTE_DIR     = 'employee-management'
    }

    stages {

        stage('Checkout Source Code') {
            steps {
                checkout scm
                sh 'git log -1 --pretty="Commit: %h - %s (%an)"'
            }
        }

        stage('Install Dependencies') {
            steps {
                sh '''#!/bin/bash
                    set -euo pipefail
                    python3 -m venv .venv
                    . .venv/bin/activate
                    pip install --upgrade pip
                    pip install -r requirements.txt
                '''
            }
        }

        stage('Run Python Tests') {
            steps {
                sh '''#!/bin/bash
                    set -euo pipefail
                    . .venv/bin/activate
                    python -m pytest -v --junitxml=test-results.xml
                '''
            }
            post {
                always {
                    junit allowEmptyResults: true,
                          testResults: 'test-results.xml'
                }
            }
        }

        stage('Build Docker Image') {
            steps {
                sh '''#!/bin/bash
                    set -euo pipefail
                    docker build \
                        -t "${IMAGE_NAME}:${IMAGE_TAG}" \
                        -t "${IMAGE_NAME}:latest" .
                    docker image ls "${IMAGE_NAME}"
                '''
            }
        }

        stage('Push Image to Docker Hub') {
            steps {
                withCredentials([
                    usernamePassword(
                        credentialsId: env.DOCKER_CREDENTIALS_ID,
                        usernameVariable: 'DH_USER',
                        passwordVariable: 'DH_PASS'
                    )
                ]) {
                    sh '''#!/bin/bash
                        set -euo pipefail
                        echo "$DH_PASS" | docker login \
                            -u "$DH_USER" --password-stdin

                        docker push "${IMAGE_NAME}:${IMAGE_TAG}"
                        docker push "${IMAGE_NAME}:latest"

                        docker logout
                    '''
                }
            }
        }

        stage('Prepare Deployment Files') {
            steps {
                sh '''#!/bin/bash
                    set -euo pipefail

                    rm -rf "${BUNDLE_DIR}"

                    mkdir -p "${BUNDLE_DIR}/nginx"

                    cp docker-compose.yml \
                       "${BUNDLE_DIR}/docker-compose.yml"

                    cp default.conf \
                       "${BUNDLE_DIR}/nginx/default.conf"

                    ls -lh "${BUNDLE_DIR}"
                '''
            }
        }

        stage('Deploy to AWS EC2') {
            steps {
                withCredentials([
                    usernamePassword(
                        credentialsId: env.DOCKER_CREDENTIALS_ID,
                        usernameVariable: 'DH_USER',
                        passwordVariable: 'DH_PASS'
                    )
                ]) {
                    sh '''#!/bin/bash
                        set -euo pipefail

                        if [ ! -f "$SSH_KEY_PATH" ]; then
                            echo "SSH key file not found: $SSH_KEY_PATH"
                            exit 1
                        fi

                        SSH_OPTS=(
                            -i "$SSH_KEY_PATH"
                            -o StrictHostKeyChecking=accept-new
                            -o UserKnownHostsFile="$WORKSPACE/.known_hosts"
                            -o ServerAliveInterval=30
                        )

                        REMOTE="$SSH_USER@$EC2_HOST"

                        echo "Connecting to EC2..."

                        ssh "${SSH_OPTS[@]}" "$REMOTE" \
                            "mkdir -p ~/${REMOTE_DIR}/nginx"

                        scp "${SSH_OPTS[@]}" \
                            "${BUNDLE_DIR}/docker-compose.yml" \
                            "$REMOTE:${REMOTE_DIR}/docker-compose.yml"

                        scp "${SSH_OPTS[@]}" \
                            "${BUNDLE_DIR}/nginx/default.conf" \
                            "$REMOTE:${REMOTE_DIR}/nginx/default.conf"

                        # Docker Hub login on EC2
                        printf '%s' "$DH_PASS" |
                            ssh "${SSH_OPTS[@]}" "$REMOTE" \
                            "docker login -u '$DH_USER' --password-stdin"

                        # Deploy application
                        ssh "${SSH_OPTS[@]}" "$REMOTE" \
                            "IMAGE_NAME='${IMAGE_NAME}' IMAGE_TAG='${IMAGE_TAG}' REMOTE_DIR='${REMOTE_DIR}' bash -s" <<'REMOTE_SCRIPT'

set -euo pipefail

cd ~/"${REMOTE_DIR}"

# Keep existing environment configuration
if [ ! -f .env ]; then
    echo "ERROR: Existing .env file not found on EC2."
    exit 1
fi

grep -v -e '^APP_TAG=' -e '^IMAGE_NAME=' .env > .env.tmp || true

echo "IMAGE_NAME=${IMAGE_NAME}" >> .env.tmp
echo "APP_TAG=${IMAGE_TAG}" >> .env.tmp

mv .env.tmp .env
chmod 600 .env

docker compose pull web
docker compose up -d --remove-orphans

docker logout
docker image prune -f > /dev/null

REMOTE_SCRIPT
                    '''
                }
            }
        }

        stage('Verify Application Deployment') {
            steps {
                sh '''#!/bin/bash
                    set -euo pipefail

                    SSH_OPTS=(
                        -i "$SSH_KEY_PATH"
                        -o StrictHostKeyChecking=accept-new
                        -o UserKnownHostsFile="$WORKSPACE/.known_hosts"
                    )

                    ssh "${SSH_OPTS[@]}" \
                        "$SSH_USER@$EC2_HOST" \
                        "cd ~/${REMOTE_DIR} && docker compose ps"

                    curl -fsS \
                        --retry 12 \
                        --retry-delay 5 \
                        --retry-connrefused \
                        --max-time 10 \
                        "http://${EC2_HOST}/health"

                    echo
                    echo "Deployment verified successfully!"
                '''
            }
        }
    }

    post {
        success {
            echo "Build #${env.BUILD_NUMBER} deployed successfully."
        }

        failure {
            echo "Build #${env.BUILD_NUMBER} failed. Check Console Output."
        }

        always {
            sh 'rm -rf "${BUNDLE_DIR}" .venv .known_hosts || true'
            sh 'docker image prune -f > /dev/null || true'
        }
    }
}
