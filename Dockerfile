# ---------- Stage 1: build the SPA ----------
FROM node:20-slim AS frontend-build
WORKDIR /src/frontend
COPY frontend-react/package.json frontend-react/package-lock.json ./
RUN npm ci
COPY frontend-react/ ./
RUN npm run build

# ---------- Stage 2: FastAPI serving the API + the built SPA ----------
FROM python:3.11-slim AS backend
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ backend/
COPY --from=frontend-build /src/frontend/dist backend/static

EXPOSE 8000
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--root-path", "/quote_vault"]
