from fastapi import FastAPI

app = FastAPI(
    title="Aegis Vector API",
    description="Predict. Protect. Reconnect.",
    version="0.1.0"
)

@app.get("/")
def root():
    return {
        "project": "Aegis Vector",
        "status": "online"
    }

@app.get("/api/health")
def health():
    return {"status": "healthy"}