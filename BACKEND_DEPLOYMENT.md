# Backend deployment notes

The FastAPI backend is now located in the `backend` folder inside the frontend repository.

Run locally from the repository root:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python -m uvicorn main:app --host 0.0.0.0 --port 8000
```

Set `NEXT_PUBLIC_API_URL` in the frontend deployment environment to the deployed backend URL.
Uploaded files are stored in `backend/datasets`; use persistent storage in production.
