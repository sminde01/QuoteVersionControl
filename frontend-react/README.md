# QuoteVault — React frontend

React (Vite) equivalent of the Streamlit frontend in `../frontend`. Same
backend, same logic — Assemblies, version history/upload/rollback/delete,
diff view, latest sheet, and global search.

## Run
    npm install
    npm run dev

Talks to the backend at `VITE_QUOTEVAULT_API` (default `http://localhost:8000`).
Copy `.env.example` to `.env` to override.

Backend must be running separately:
    cd ../backend && uvicorn app.main:app --reload --port 8000

Dev server: http://localhost:3000
