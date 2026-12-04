.PHONY: up down run test train loadtest bootstrap
up:        ; docker compose up --build -d && echo "UI http://localhost:8000  Grafana http://localhost:3000  Prometheus http://localhost:9090"
down:      ; docker compose down
run:       ; ./run.sh
train:     ; python3 -m app.train
bootstrap: ; python3 -m app.cli bootstrap
test:      ; python3 -m pytest -q tests
loadtest:  ; python3 loadtest/loadtest.py --base http://localhost:8000
