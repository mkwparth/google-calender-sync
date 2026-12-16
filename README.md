# Google Calendar Sync

## Milestone 1 · Run the API

Start here to follow a single HTTP request through FastAPI. The health route checks that the API process can answer. Calendar access and PostgreSQL connectivity come in later milestones.

### Run locally

Use Python 3.12. Open a terminal in the project directory containing this README. On Windows, run these commands in PowerShell.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

On macOS or Linux, use the following commands.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs. Expand **GET /health**, select **Try it out**, then **Execute**. The expected HTTP status is 200 and the response body is `{"status":"ok"}`. You can also open http://127.0.0.1:8000/health directly. Press Ctrl+C in the terminal to stop the server.

### Trace the request in app/main.py

1. At startup, Uvicorn imports the module `app.main` and serves the FastAPI object named `app`. Those are the two parts of `app.main:app`.
2. When Python loads the module, `@app.get("/health", ...)` registers the function below it as the handler for that method and path.
3. When you request `GET /health`, FastAPI calls `health()`. The function constructs a Pydantic model. Its `Literal["ok"]` annotation allows one specific value for the status field.
4. FastAPI serializes the result as JSON. The declared response model also supplies the response schema shown in Swagger at `/docs`.

### Try a change yourself

Add a required string field called `service` to `HealthResponse` and pass `service="calendar-sync"` when the handler builds the model. Save your changes and try the route again. Look for the new field in both the JSON response and the Swagger response schema. Why did you need to edit both the model and the return statement?

### Later milestones

2. Connect PostgreSQL, model an event in SQLAlchemy, and apply the first Alembic migration during setup.
3. Build and validate the five local event endpoints, including recurrence configuration and whole-series edits.
4. Connect one Google Calendar through OAuth and send API changes to Google, including recurring series.
5. Import Google-side changes automatically and test repeated deliveries, restarts, and failure recovery. Record the final demonstration.
