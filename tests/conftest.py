import os

# Loaded before the test modules import config.py: keeps test runs out of LangSmith.
os.environ["LANGSMITH_TRACING"] = "false"
