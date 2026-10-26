install:
	@uv sync
clean:
	@find . -type d -name ".mypy_cache" -exec rm -rf {} +
	@find . -type d -name "__pycache__" -exec rm -rf {} +
	@find . -type d -name ".venv" -exec rm -rf {} +
lint:
	@flake8 src