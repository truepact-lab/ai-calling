import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  Calendar,
  CheckCircle2,
  ExternalLink,
  Mail,
  MessageSquare,
  Phone,
  PhoneCall,
  Plus,
  Radio,
  RefreshCw,
  Send,
  User,
  Users,
  X,
} from "lucide-react";
import {
  createLead,
  fetchHealth,
  fetchLeads,
  getCallEventsWebSocketUrl,
  sendWhatsAppDemo,
  startCall,
  uploadLeadsCSV,
} from "./lib/api.js";
import LeadTable, { StatusBadge } from "./components/LeadTable.jsx";
import CallLogs from "./components/CallLogs.jsx";
import LiveCallModal from "./components/LiveCallModal.jsx";

function StatCard({ label, value, helper, icon: Icon, accent = "slate" }) {
  const accentCls =
    accent === "emerald"
      ? "bg-emerald-50 text-emerald-700 border-emerald-200"
      : "bg-slate-50 text-slate-700 border-[#E5E7EB]";
  return (
    <div className="rounded-xl border border-[#E5E7EB] bg-white p-5">
      <div className="flex items-start justify-between">
        <div>
          <p className="text-xs font-medium text-slate-500">{label}</p>
          <p className="mt-2 text-2xl font-semibold tracking-tight text-slate-900">
            {value}
          </p>
          {helper && <p className="mt-1 text-[11px] text-slate-400">{helper}</p>}
        </div>
        <div
          className={`flex h-9 w-9 items-center justify-center rounded-lg border ${accentCls}`}
        >
          <Icon className="h-4 w-4" />
        </div>
      </div>
    </div>
  );
}

function formatDuration(seconds) {
  const s = Number(seconds || 0);
  const mins = Math.floor(s / 60);
  const rem = s % 60;
  return `${mins}m ${String(rem).padStart(2, "0")}s`;
}

export default function App() {
  const [health, setHealth] = useState(null);
  const [leads, setLeads] = useState([]);
  const [loading, setLoading] = useState(true);
  const [errorBanner, setErrorBanner] = useState("");
  const [toast, setToast] = useState(null);

  const [activeTab, setActiveTab] = useState("leads");
  const [statusFilter, setStatusFilter] = useState("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [uploadingCSV, setUploadingCSV] = useState(false);

  const [selectedLead, setSelectedLead] = useState(null);
  const [callingLeadId, setCallingLeadId] = useState(null);
  const [sendingWhatsApp, setSendingWhatsApp] = useState(false);
  const [bulkDialState, setBulkDialState] = useState({
    running: false,
    current: 0,
    total: 0,
  });

  const [liveSession, setLiveSession] = useState(null);
  const [liveModalOpen, setLiveModalOpen] = useState(false);
  const [interimText, setInterimText] = useState("");

  const [addModalOpen, setAddModalOpen] = useState(false);
  const [newLeadForm, setNewLeadForm] = useState({
    project_name: "",
    builder_name: "",
    location: "",
    contact_name: "",
    phone: "",
  });
  const [savingLead, setSavingLead] = useState(false);

  const toastTimerRef = useRef(null);

  const showToast = useCallback((message, tone = "success") => {
    setToast({ message, tone });
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    toastTimerRef.current = setTimeout(() => setToast(null), 4000);
  }, []);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorBanner("");
    try {
      const [healthRes, leadsRes] = await Promise.all([
        fetchHealth().catch(() => null),
        fetchLeads(),
      ]);
      if (healthRes) setHealth(healthRes);
      setLeads(Array.isArray(leadsRes) ? leadsRes : []);
      setSelectedLead((prev) => {
        if (!prev) return null;
        return (leadsRes || []).find((l) => l.id === prev.id) || prev;
      });
    } catch (err) {
      setErrorBanner(
        err.message || "Unable to connect to the FastAPI backend at localhost:8000."
      );
      fetchHealth()
        .then((h) => setHealth(h))
        .catch(() => null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // Subscribe to backend live call events WebSocket
  useEffect(() => {
    let ws;
    let reconnectTimer;
    let disposed = false;

    const connect = () => {
      if (disposed) return;
      try {
        ws = new WebSocket(getCallEventsWebSocketUrl());
        ws.onmessage = (event) => {
          try {
            const msg = JSON.parse(event.data);
            if (msg.type === "snapshot" && msg.active_calls?.length > 0) {
              setLiveSession(msg.active_calls[0]);
            } else if (msg.type === "call_status") {
              setLiveSession((prev) => {
                if (msg.status === "completed") {
                  loadData();
                  return prev && prev.lead_id === msg.lead_id
                    ? { ...prev, status: "completed" }
                    : prev;
                }
                return {
                  ...(prev && prev.lead_id === msg.lead_id ? prev : { transcript: [] }),
                  lead_id: msg.lead_id,
                  call_sid: msg.call_sid,
                  project_name: msg.project_name || prev?.project_name,
                  contact_name: msg.contact_name || prev?.contact_name,
                  phone: msg.phone || prev?.phone,
                  status: msg.status,
                  stt_provider: msg.stt_provider || prev?.stt_provider,
                };
              });
              if (msg.status === "completed") setInterimText("");
            } else if (msg.type === "interim") {
              setInterimText(msg.text || "");
            } else if (msg.type === "transcript" && msg.entry) {
              setInterimText("");
              setLiveSession((prev) => {
                const base = prev || {
                  lead_id: msg.lead_id,
                  call_sid: msg.call_sid,
                  project_name: msg.project_name,
                  status: "in_progress",
                  transcript: [],
                };
                return {
                  ...base,
                  transcript: [...(base.transcript || []), msg.entry],
                };
              });
            }
          } catch {
            // ignore malformed frames
          }
        };
        ws.onclose = () => {
          if (!disposed) {
            reconnectTimer = setTimeout(connect, 3500);
          }
        };
      } catch {
        // retry on next cycle
      }
    };

    connect();
    return () => {
      disposed = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (ws) ws.close();
    };
  }, [loadData]);

  const filteredLeads = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return leads.filter((lead) => {
      if (statusFilter !== "all" && lead.interest_level !== statusFilter) {
        return false;
      }
      if (!q) return true;
      return (
        (lead.project_name || "").toLowerCase().includes(q) ||
        (lead.builder_name || "").toLowerCase().includes(q) ||
        (lead.location || "").toLowerCase().includes(q) ||
        (lead.contact_name || "").toLowerCase().includes(q) ||
        (lead.decision_maker_name || "").toLowerCase().includes(q) ||
        (lead.phone || "").toLowerCase().includes(q)
      );
    });
  }, [leads, statusFilter, searchQuery]);

  const stats = useMemo(() => {
    const total = leads.length;
    const callsMade = leads.filter(
      (l) =>
        (l.call_status && l.call_status !== "pending") ||
        l.call_duration_sec > 0 ||
        Boolean(l.call_transcript)
    ).length;
    const hotWarm = leads.filter(
      (l) => l.interest_level === "hot" || l.interest_level === "warm"
    ).length;
    const whatsappSent = leads.filter((l) => Boolean(l.whatsapp_sent)).length;
    return { total, callsMade, hotWarm, whatsappSent };
  }, [leads]);

  const handleUploadCSV = async (file) => {
    setUploadingCSV(true);
    try {
      const res = await uploadLeadsCSV(file);
      showToast(
        `Imported ${res.inserted_count} lead(s)${
          res.skipped_count ? ` (${res.skipped_count} skipped)` : ""
        }.`
      );
      await loadData();
    } catch (err) {
      showToast(err.message || "CSV upload failed.", "error");
    } finally {
      setUploadingCSV(false);
    }
  };

  const handleCallLead = async (lead, { openMonitor = true } = {}) => {
    setCallingLeadId(lead.id);
    try {
      const res = await startCall({
        lead_id: lead.id,
        phone: lead.phone,
        project_name: lead.project_name,
        contact_name: lead.decision_maker_name || lead.contact_name || "",
      });
      setLiveSession({
        lead_id: lead.id,
        call_sid: res.call_sid,
        project_name: lead.project_name,
        contact_name: lead.decision_maker_name || lead.contact_name || "",
        phone: lead.phone,
        status: "initiated",
        transcript: [],
      });
      if (openMonitor) setLiveModalOpen(true);
      showToast(`Dialing ${lead.project_name} via ${res.provider}...`);
      await loadData();
    } catch (err) {
      showToast(err.message || "Failed to initiate outbound call.", "error");
    } finally {
      setCallingLeadId(null);
    }
  };

  const handleBulkDial = async (targets) => {
    setBulkDialState({ running: true, current: 0, total: targets.length });
    let succeeded = 0;
    for (let i = 0; i < targets.length; i += 1) {
      setBulkDialState({ running: true, current: i + 1, total: targets.length });
      try {
        await startCall({
          lead_id: targets[i].id,
          phone: targets[i].phone,
          project_name: targets[i].project_name,
          contact_name: targets[i].decision_maker_name || targets[i].contact_name || "",
        });
        succeeded += 1;
      } catch (err) {
        showToast(
          `Skipped ${targets[i].project_name}: ${err.message}`,
          "error"
        );
      }
      // Small spacing between outbound triggers to respect carrier CPS limits
      if (i < targets.length - 1) {
        await new Promise((r) => setTimeout(r, 1500));
      }
    }
    setBulkDialState({ running: false, current: 0, total: 0 });
    showToast(`Bulk dial triggered ${succeeded} of ${targets.length} call(s).`);
    await loadData();
  };

  const handleSendWhatsApp = async (lead) => {
    setSendingWhatsApp(true);
    try {
      const res = await sendWhatsAppDemo({
        lead_id: lead.id,
        phone: lead.whatsapp_number || lead.phone,
        project_name: lead.project_name,
        contact_name: lead.decision_maker_name || lead.contact_name || "there",
      });
      if (res.sent) {
        showToast(`3D walkthrough link sent on WhatsApp to ${res.recipient}.`);
        await loadData();
      } else {
        showToast(res.message || res.error || "WhatsApp send skipped.", "error");
      }
    } catch (err) {
      showToast(err.message || "WhatsApp send failed.", "error");
    } finally {
      setSendingWhatsApp(false);
    }
  };

  const handleCreateLead = async (event) => {
    event.preventDefault();
    if (!newLeadForm.project_name.trim() || !newLeadForm.phone.trim()) {
      showToast("Project name and phone number are required.", "error");
      return;
    }
    setSavingLead(true);
    try {
      await createLead(newLeadForm);
      setNewLeadForm({
        project_name: "",
        builder_name: "",
        location: "",
        contact_name: "",
        phone: "",
      });
      setAddModalOpen(false);
      showToast("Lead added successfully.");
      await loadData();
    } catch (err) {
      showToast(err.message || "Failed to add lead.", "error");
    } finally {
      setSavingLead(false);
    }
  };

  const integrations = health?.integrations || null;
  const unconfigured = integrations
    ? Object.entries({
        Supabase: integrations.supabase,
        Gemini: integrations.gemini,
        Telephony: integrations.telephony,
        ElevenLabs: integrations.elevenlabs,
      })
        .filter(([, ok]) => !ok)
        .map(([name]) => name)
    : [];

  return (
    <div className="min-h-screen bg-[#FAFAFA] text-[#111827]">
      {/* Top Header */}
      <header className="sticky top-0 z-30 border-b border-[#E5E7EB] bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-slate-900 text-sm font-semibold text-white">
              TP
            </div>
            <div>
              <h1 className="text-sm font-semibold tracking-tight text-slate-900">
                TRUEPACT AI Voice Agent
              </h1>
              <p className="text-[11px] text-slate-500">
                Hyderabad High-Rise B2B Outbound Sales ·{" "}
                {integrations?.telephony_provider
                  ? integrations.telephony_provider.toUpperCase()
                  : "Exotel / Twilio"}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {liveSession && (
              <button
                type="button"
                onClick={() => setLiveModalOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-700 hover:bg-emerald-100"
              >
                <Radio className="h-3.5 w-3.5 animate-pulse" />
                Live Call Monitor
              </button>
            )}

            <a
              href="https://3d-sample-realestate.vercel.app/"
              target="_blank"
              rel="noreferrer"
              className="hidden items-center gap-1.5 rounded-lg border border-[#E5E7EB] bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 sm:inline-flex"
            >
              3D Demo Link
              <ExternalLink className="h-3 w-3 text-slate-400" />
            </a>

            <button
              type="button"
              onClick={loadData}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-[#E5E7EB] bg-white text-slate-600 hover:bg-slate-50"
              aria-label="Refresh leads"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            </button>

            <button
              type="button"
              onClick={() => setAddModalOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
            >
              <Plus className="h-3.5 w-3.5" />
              Add Lead
            </button>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-6">
        {/* Toast notification */}
        {toast && (
          <div
            className={`fixed bottom-5 right-5 z-50 flex items-center gap-2 rounded-xl border px-4 py-2.5 text-xs font-medium shadow-lg ${
              toast.tone === "error"
                ? "border-rose-200 bg-white text-rose-700"
                : "border-emerald-200 bg-white text-emerald-800"
            }`}
          >
            {toast.tone === "error" ? (
              <AlertCircle className="h-4 w-4 shrink-0" />
            ) : (
              <CheckCircle2 className="h-4 w-4 shrink-0" />
            )}
            <span>{toast.message}</span>
          </div>
        )}

        {/* Configuration / API warning banner */}
        {(errorBanner || unconfigured.length > 0) && (
          <div className="flex flex-col gap-1 rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-3 text-xs text-amber-900 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-start gap-2">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              <div>
                {errorBanner ? (
                  <span className="font-medium">{errorBanner}</span>
                ) : (
                  <span>
                    Pending API keys in <code className="font-mono">backend/.env</code>:{" "}
                    <strong>{unconfigured.join(", ")}</strong>. Add them to enable live
                    calling and Supabase storage.
                  </span>
                )}
              </div>
            </div>
          </div>
        )}

        {/* Top Stats Bar */}
        <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <StatCard
            label="Total Leads"
            value={stats.total}
            helper="Hyderabad builder pipeline"
            icon={Users}
          />
          <StatCard
            label="Calls Made"
            value={stats.callsMade}
            helper="Outbound attempts logged"
            icon={PhoneCall}
          />
          <StatCard
            label="Hot / Warm Leads"
            value={stats.hotWarm}
            helper="Qualified for 5-min demo"
            icon={CheckCircle2}
            accent="emerald"
          />
          <StatCard
            label="WhatsApp Demos Sent"
            value={stats.whatsappSent}
            helper="3D walkthrough links delivered"
            icon={MessageSquare}
            accent="emerald"
          />
        </section>

        {/* Tabs */}
        <div className="flex items-center justify-between">
          <div className="inline-flex rounded-lg border border-[#E5E7EB] bg-white p-1">
            <button
              type="button"
              onClick={() => setActiveTab("leads")}
              className={`rounded-md px-3.5 py-1.5 text-xs font-medium transition ${
                activeTab === "leads"
                  ? "bg-slate-900 text-white"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Builder Leads ({leads.length})
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("logs")}
              className={`rounded-md px-3.5 py-1.5 text-xs font-medium transition ${
                activeTab === "logs"
                  ? "bg-slate-900 text-white"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Call Logs ({stats.callsMade})
            </button>
          </div>
        </div>

        {/* Active View */}
        {activeTab === "leads" ? (
          <LeadTable
            leads={filteredLeads}
            loading={loading}
            statusFilter={statusFilter}
            onStatusFilterChange={setStatusFilter}
            searchQuery={searchQuery}
            onSearchQueryChange={setSearchQuery}
            onUploadCSV={handleUploadCSV}
            uploadingCSV={uploadingCSV}
            onCallLead={handleCallLead}
            onBulkDial={handleBulkDial}
            callingLeadId={callingLeadId}
            bulkDialState={bulkDialState}
            onSelectLead={setSelectedLead}
            selectedLeadId={selectedLead?.id}
          />
        ) : (
          <CallLogs
            leads={filteredLeads}
            onSelectLead={setSelectedLead}
            selectedLeadId={selectedLead?.id}
          />
        )}
      </main>

      {/* Right-Hand Call History / Transcript Drawer */}
      {selectedLead && (
        <div
          className="fixed inset-0 z-40 flex justify-end bg-slate-900/20"
          onClick={() => setSelectedLead(null)}
        >
          <aside
            className="flex h-full w-full max-w-lg flex-col border-l border-[#E5E7EB] bg-white shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between border-b border-[#E5E7EB] px-5 py-4">
              <div>
                <div className="flex items-center gap-2">
                  <h2 className="text-base font-semibold text-slate-900">
                    {selectedLead.project_name}
                  </h2>
                  <StatusBadge status={selectedLead.interest_level} />
                </div>
                <p className="mt-0.5 text-xs text-slate-500">
                  {selectedLead.builder_name || "Builder"} ·{" "}
                  {selectedLead.location || "Hyderabad"}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSelectedLead(null)}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                aria-label="Close drawer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 space-y-5 overflow-y-auto p-5">
              {/* Quick contact details */}
              <div className="grid grid-cols-2 gap-3 rounded-xl border border-[#E5E7EB] bg-[#FAFAFA] p-3.5 text-xs">
                <div className="flex items-start gap-2">
                  <User className="mt-0.5 h-3.5 w-3.5 text-slate-400" />
                  <div>
                    <div className="text-[11px] text-slate-400">Decision Maker</div>
                    <div className="font-medium text-slate-800">
                      {selectedLead.decision_maker_name ||
                        selectedLead.contact_name ||
                        "—"}
                    </div>
                  </div>
                </div>
                <div className="flex items-start gap-2">
                  <Phone className="mt-0.5 h-3.5 w-3.5 text-slate-400" />
                  <div>
                    <div className="text-[11px] text-slate-400">Phone / WhatsApp</div>
                    <div className="font-mono font-medium text-slate-800">
                      {selectedLead.whatsapp_number || selectedLead.phone}
                    </div>
                  </div>
                </div>
                <div className="flex items-start gap-2">
                  <Mail className="mt-0.5 h-3.5 w-3.5 text-slate-400" />
                  <div className="min-w-0">
                    <div className="text-[11px] text-slate-400">Email</div>
                    <div className="truncate font-medium text-slate-800">
                      {selectedLead.email || "—"}
                    </div>
                  </div>
                </div>
                <div className="flex items-start gap-2">
                  <Calendar className="mt-0.5 h-3.5 w-3.5 text-slate-400" />
                  <div>
                    <div className="text-[11px] text-slate-400">Demo Slot</div>
                    <div className="font-medium text-emerald-700">
                      {selectedLead.demo_slot || "Not scheduled"}
                    </div>
                  </div>
                </div>
              </div>

              {/* Call Summary */}
              <div>
                <div className="mb-1.5 flex items-center justify-between">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                    AI Call Summary
                  </h3>
                  <span className="font-mono text-[11px] text-slate-400">
                    Duration: {formatDuration(selectedLead.call_duration_sec)}
                  </span>
                </div>
                <div className="rounded-xl border border-[#E5E7EB] bg-white p-3.5 text-xs leading-relaxed text-slate-700">
                  {selectedLead.call_summary ||
                    "No call summary captured yet. Complete an AI call to generate an automatic Gemini summary."}
                </div>
              </div>

              {/* Full Transcript */}
              <div>
                <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
                  Full Call Transcript
                </h3>
                <div className="max-h-80 overflow-y-auto rounded-xl border border-[#E5E7EB] bg-[#FAFAFA] p-3.5">
                  {selectedLead.call_transcript ? (
                    <pre className="whitespace-pre-wrap font-sans text-xs leading-relaxed text-slate-700">
                      {selectedLead.call_transcript}
                    </pre>
                  ) : (
                    <p className="text-xs text-slate-400">
                      No transcript saved for this lead yet.
                    </p>
                  )}
                </div>
              </div>
            </div>

            {/* Drawer Actions */}
            <div className="flex items-center gap-2 border-t border-[#E5E7EB] bg-white px-5 py-3.5">
              <button
                type="button"
                disabled={sendingWhatsApp}
                onClick={() => handleSendWhatsApp(selectedLead)}
                className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-[#E5E7EB] bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
              >
                <Send className="h-3.5 w-3.5" />
                {selectedLead.whatsapp_sent ? "Resend 3D Link" : "Send WhatsApp 3D Link"}
              </button>
              <button
                type="button"
                disabled={
                  selectedLead.interest_level === "dnd" ||
                  callingLeadId === selectedLead.id
                }
                onClick={() => handleCallLead(selectedLead)}
                className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-slate-900 px-3 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300"
              >
                <PhoneCall className="h-3.5 w-3.5" />
                {selectedLead.interest_level === "dnd" ? "Marked DND" : "Call Now"}
              </button>
            </div>
          </aside>
        </div>
      )}

      {/* Add Lead Modal */}
      {addModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/30 p-4 backdrop-blur-[1px]"
          onClick={() => setAddModalOpen(false)}
        >
          <form
            onSubmit={handleCreateLead}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-xl"
          >
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-900">
                Add Builder Lead
              </h2>
              <button
                type="button"
                onClick={() => setAddModalOpen(false)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-3">
              {[
                { key: "project_name", label: "Project Name *", placeholder: "My Home Apas", required: true },
                { key: "builder_name", label: "Builder Name", placeholder: "My Home Group" },
                { key: "location", label: "Location", placeholder: "Kokapet, Hyderabad" },
                { key: "contact_name", label: "Contact Name", placeholder: "Rajesh Rao" },
                { key: "phone", label: "Phone Number *", placeholder: "9848011223", required: true },
              ].map((field) => (
                <div key={field.key}>
                  <label className="mb-1 block text-xs font-medium text-slate-600">
                    {field.label}
                  </label>
                  <input
                    type="text"
                    required={field.required}
                    value={newLeadForm[field.key]}
                    onChange={(e) =>
                      setNewLeadForm((prev) => ({
                        ...prev,
                        [field.key]: e.target.value,
                      }))
                    }
                    placeholder={field.placeholder}
                    className="w-full rounded-lg border border-[#E5E7EB] px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-slate-400 focus:outline-none"
                  />
                </div>
              ))}
            </div>

            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setAddModalOpen(false)}
                className="rounded-lg border border-[#E5E7EB] bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={savingLead}
                className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-60"
              >
                {savingLead ? "Saving..." : "Save Lead"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Real-time Call Monitor Modal */}
      <LiveCallModal
        open={liveModalOpen}
        session={liveSession}
        interimText={interimText}
        onClose={() => setLiveModalOpen(false)}
      />
    </div>
  );
}
