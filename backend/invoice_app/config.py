"""All settings come from environment variables: .env on your computer, Terraform in Azure."""
import os


def flag(name):
    return os.environ.get(name, "").lower() == "true"


# Azure. An empty value switches that service to its local replacement.
FOUNDRY_ENDPOINT = os.environ.get("FOUNDRY_ENDPOINT", "").rstrip("/")     # https://<name>.cognitiveservices.azure.com
STORAGE_ACCOUNT = os.environ.get("STORAGE_ACCOUNT", "")
QUEUE_NAME = os.environ.get("QUEUE_NAME", "invoices")
LOCAL_FILES = os.environ.get("LOCAL_FILES", "/data")

# Models. LLM_BASE_URL is only for a local model, for example Ollama: http://host.docker.internal:11434/v1
CHAT_MODEL = os.environ.get("CHAT_MODEL", "gpt-5.6-luna")
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "text-embedding-3-small")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "")
ANALYZER_ID = os.environ.get("ANALYZER_ID", "supplier_invoice_v1")

# Sign-in. "entra": Container Apps signs the user in. "demo": the user is picked in the UI.
AUTH_MODE = os.environ.get("AUTH_MODE", "demo")
DEMO_USERS = AUTH_MODE == "demo" or flag("DEMO_USERS")
MCP_API_KEY = os.environ.get("MCP_API_KEY", "")

# Agent route. Off = the app works without it and the menu entry is hidden.
AGENTS_ENABLED = flag("AGENTS_ENABLED")
AGENT_URL = os.environ.get("AGENT_URL", "http://supervisor:8088/invocations")     # the supervisor: local container or AI Foundry
AGENT_PROJECT_ENDPOINT = os.environ.get("AGENT_PROJECT_ENDPOINT", "")             # set when the agents run in AI Foundry
SUPERVISOR = "invoice-supervisor"                                                 # hosted agent, and its database user

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_PAGES = 10


class AppError(Exception):
    """An error with a message the user can act on."""
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status
