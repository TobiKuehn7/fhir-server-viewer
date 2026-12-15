.PHONY: build up down logs test ps migrate

build:
	docker compose build

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f --tail=100

ps:
	docker compose ps

migrate:
	docker compose run --rm migrate

test:
	docker compose run --rm --no-deps worker pytest
