const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");

async function request(path, options = {}) {
  const url = `${API_BASE_URL}${path}`;
  const response = await fetch(url, options);
  const contentType = response.headers.get("content-type") || "";
  const data = contentType.includes("application/json")
    ? await response.json()
    : await response.text();

  if (!response.ok) {
    const message =
      (data && typeof data === "object" && (data.detail || data.message)) ||
      `Request failed with status ${response.status}`;
    const err = new Error(message);
    err.status = response.status;
    throw err;
  }
  return data;
}

export async function fetchHealth() {
  return request("/api/health");
}

export async function fetchLeads({ status = "", search = "" } = {}) {
  const params = new URLSearchParams();
  if (status && status !== "all") params.set("status", status);
  if (search.trim()) params.set("search", search.trim());
  const qs = params.toString();
  return request(`/api/leads${qs ? `?${qs}` : ""}`);
}

export async function createLead(payload) {
  return request("/api/leads", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function updateLead(leadId, payload) {
  return request(`/api/leads/${encodeURIComponent(leadId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function uploadLeadsCSV(file) {
  const formData = new FormData();
  formData.append("file", file);
  return request("/api/leads/upload", {
    method: "POST",
    body: formData,
  });
}

export async function startCall({ lead_id, phone, project_name, contact_name }) {
  return request("/api/calls/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      lead_id,
      phone,
      project_name,
      contact_name: contact_name || "",
    }),
  });
}

export async function sendWhatsAppDemo({ lead_id, phone, project_name, contact_name }) {
  return request("/api/whatsapp/send-demo", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      lead_id,
      phone,
      project_name,
      contact_name: contact_name || "",
    }),
  });
}

export function getCallEventsWebSocketUrl() {
  if (API_BASE_URL) {
    const wsBase = API_BASE_URL.replace(/^http/, "ws");
    return `${wsBase}/api/calls/events`;
  }
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}/api/calls/events`;
}
