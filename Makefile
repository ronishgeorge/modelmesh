.PHONY: help install dev test lint format type-check coverage docker-build docker-up docker-down clean migrate seed

help:
	@echo "Available targets:"
	@echo "  install       Install production deps"
	@echo "  dev           Install dev deps + editable package"
	@echo "  test          Run tests with pytest"
	@echo "  coverage      Run tests with coverage report"
	@echo "  lint          Run ruff"
	@echo "  format        Run black"
	@echo "  type-check    Run mypy"
	@echo "  docker-build  Build the modelmesh docker image"
	@echo "  docker-up     Bring up full stack (api+pg+redis+prom+grafana)"
	@echo "  docker-down   Tear down the stack"
	@echo "  clean         Remove caches and build artifacts"

install:
	pip3 install -r requirements.txt

dev:
	pip3 install -r requirements.txt
	pip3 install -e .

test:
	PYTHONPATH=src pytest tests/ -v

coverage:
	PYTHONPATH=src pytest tests/ -v --cov=src/modelmesh --cov-report=term-missing --cov-report=html

lint:
	ruff check src/ tests/

format:
	black src/ tests/

type-check:
	mypy src/modelmesh

docker-build:
	docker build -t modelmesh:latest .

docker-up:
	docker-compose up -d

docker-down:
	docker-compose down -v

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage build dist *.egg-info
	find . -type d -name __pycache__ -exec rm -rf {} +
