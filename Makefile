install:
	@uv sync
clean:
	@find . -type d -name ".mypy_cache" -exec rm -rf {} +
	@find . -type d -name "__pycache__" -exec rm -rf {} +
	@find . -type d -name ".venv" -exec rm -rf {} +
lint:
	@flake8 src agent_mbpp.py agent_swebench.py mcp_tools_mbpp.py mcp_tools_swebench.py tests
	@mypy src agent_mbpp.py agent_swebench.py mcp_tools_mbpp.py mcp_tools_swebench.py tests
test:
	@uv run python -m unittest discover -s tests -v
