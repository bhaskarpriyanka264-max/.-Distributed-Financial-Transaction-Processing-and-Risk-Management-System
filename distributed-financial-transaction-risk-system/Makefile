.PHONY: install run test up down logs clean

install:
	python -m pip install -r requirements.txt

run:
	uvicorn app.main:app --reload

test:
	pytest -q

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f api outbox-dispatcher event-worker

clean:
	docker compose down -v
