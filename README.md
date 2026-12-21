# Employee Management System

Flask + MySQL + Nginx app deployed with Docker Compose, built and shipped by Jenkins to AWS EC2.

## Features
Add, list, edit and delete employees (name, email, department, position, salary). `/health` checks the database.

## Architecture
- Nginx (port 80) -> Flask `web` (port 5000) -> MySQL `db` (named volume)

## Run locally
```
cp .env.example .env
docker build -t najil123/flask-mysql-notes:latest .
docker compose up -d
```
Open `http://localhost` and `http://localhost/health`.

## Jenkins credentials
- `dockerhub-creds` (username/password)
- `ec2-ssh-key` (SSH private key)
- `ec2-host` (secret text: EC2 public IP)
- `ems-env-file` (secret file: your filled `.env`)

The pipeline pulls the image on EC2 (`docker compose pull web`), then runs `docker compose up -d`.

## Login and roles
Set `SECRET_KEY`, `ADMIN_EMAIL`, `ADMIN_PASSWORD` in `.env` (on EC2: `~/employee-management/.env`).
The first admin is created at startup. Create HR/employee logins from each employee's profile page.

## Local run
`mkdir -p nginx && cp default.conf nginx/`, then `docker build -t najil123/flask-mysql-notes:latest . && docker compose up -d`

## Tests
`pip install -r requirements.txt && python -m pytest -v`

## Backup before deploying (on EC2)
`docker compose exec -T db sh -c 'mysqldump -uroot -p"$MYSQL_ROOT_PASSWORD" "$MYSQL_DATABASE"' > backup.sql`

## Rollback
Set `APP_TAG=<previous build number>` in `.env`, then `docker compose pull web && docker compose up -d web`.
Schema changes are additive, so no database restore is needed. Note: the old image has no login.
