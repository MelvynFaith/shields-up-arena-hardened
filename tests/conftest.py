import os

# Set before any test imports the app.
os.environ["AUTH_MODE"] = "dev"
for name in ("GOOGLE_CLOUD_AGENT_ENGINE_ID", "K_SERVICE", "APP_ENV", "ROLE_BINDINGS"):
    os.environ.pop(name, None)
