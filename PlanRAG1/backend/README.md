# Backend

## Recommended structure

```text
backend/
  api/
    routes/
      health.py
      qa.py
  core/
    bootstrap.py
  schemas/
    qa.py
  services/
    planrag_service.py
  main.py
src/
  ... existing core business logic ...
```

## Minimal API

- `GET /health`
- `POST /api/v1/qa/ask`
