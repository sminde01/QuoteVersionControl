import axios from "axios";

// All endpoints are served under /api (see backend/app/main.py). In production
// the SPA is served from the /quote_vault/ subpath, so import.meta.env.BASE_URL
// is "/quote_vault/" and API calls resolve to /quote_vault/api/... (nginx strips
// /quote_vault before the container sees /api/...). In dev the backend runs on
// localhost:8000. VITE_QUOTEVAULT_API overrides both if set.
const BASE =
  import.meta.env.VITE_QUOTEVAULT_API ||
  (import.meta.env.DEV ? "http://localhost:8000/api" : `${import.meta.env.BASE_URL}api`);

// Auth is upstream (SSO cookie) — the backend reads it, decodes the JWT and
// returns {email, role} from /me. withCredentials is required for that
// cookie to actually be sent to the API (see backend/app/main.py CORS setup).
const client = axios.create({
  baseURL: BASE,
  withCredentials: true,
});

function unwrap(promise) {
  return promise
    .then((r) => r.data)
    .catch((err) => {
      const detail = err.response?.data?.detail;
      throw new Error(detail || err.message);
    });
}

export const BASE_URL = BASE;

export function getMe() {
  return unwrap(client.get("/me"));
}

export function listAssemblies() {
  return unwrap(client.get("/assemblies"));
}

export function createAssembly(pn, name) {
  return unwrap(client.post("/assemblies", { pn, name }));
}

export function getAssembly(pn) {
  return unwrap(client.get(`/assemblies/${pn}`));
}

export function updateAssembly(pn, updates) {
  return unwrap(client.patch(`/assemblies/${pn}`, updates));
}

export function deleteAssembly(pn) {
  return unwrap(client.delete(`/assemblies/${pn}`));
}

export function uploadVersion(pn, file, label = "") {
  const form = new FormData();
  form.append("file", file);
  form.append("label", label);
  return unwrap(client.post(`/assemblies/${pn}/versions`, form));
}

export function getVersion(pn, v) {
  return unwrap(client.get(`/assemblies/${pn}/versions/${v}`));
}

export function downloadVersionUrl(pn, v) {
  return `${BASE}/assemblies/${pn}/versions/${v}/download`;
}

export function deleteVersion(pn, v) {
  return unwrap(client.delete(`/assemblies/${pn}/versions/${v}`));
}

export function getDiff(pn, base, target) {
  return unwrap(client.get(`/assemblies/${pn}/diff`, { params: { base, target } }));
}

export function rollback(pn, v) {
  return unwrap(client.post(`/assemblies/${pn}/rollback`, { v }));
}

export function uploadBom(pn, file) {
  const form = new FormData();
  form.append("file", file);
  return unwrap(client.post(`/assemblies/${pn}/bom`, form));
}

export function getBom(pn) {
  return unwrap(client.get(`/assemblies/${pn}/bom`));
}

export function uploadAllBom(file) {
  const form = new FormData();
  form.append("file", file);
  return unwrap(client.post("/all-bom", form));
}

export function getAllBomStatus() {
  return unwrap(client.get("/all-bom/status"));
}

export function getGeneratedBom(pn) {
  return unwrap(client.get(`/assemblies/${pn}/bom/generated`));
}

export function validate(pn, v) {
  return unwrap(client.get(`/assemblies/${pn}/validate`, { params: { v } }));
}

export function search(q) {
  return unwrap(client.get("/search", { params: { q } }));
}

export function auditLog(pn) {
  return unwrap(client.get("/audit", { params: pn ? { pn } : {} }));
}
