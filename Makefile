.PHONY: dev tables

dev:
	uv run uvicorn app.main:app --reload

tables:
	sqlite3 app.db ".tables"
