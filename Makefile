.PHONY: install test lint typecheck run review status clean

PYTHON ?= python3

install:
	$(PYTHON) -m pip install -e ".[dev]"

test:
	$(PYTHON) -m pytest -q

lint:
	ruff check .
	ruff format --check .

typecheck:
	mypy src scripts

run:
	openloop run

review:
	openloop review

status:
	openloop status

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov build dist
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
