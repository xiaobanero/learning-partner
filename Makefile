.PHONY: check e2e

check:
	python -m ruff check backend
	python -m pytest backend/tests
	npm --prefix frontend run test

e2e:
	npm --prefix frontend run e2e
