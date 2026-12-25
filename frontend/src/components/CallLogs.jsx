import { CheckCircle2, Clock, FileText, PhoneOff } from "lucide-react";
import { StatusBadge } from "./LeadTable.jsx";

function formatDuration(seconds) {
  const s = Number(seconds || 0);
  if (!s || s < 0) return "0:00";
  const mins = Math.floor(s / 60);
  const rem = s % 60;
  return `${mins}:${String(rem).padStart(2, "0")}`;
}

function CallStatusPill({ status }) {
  const s = (status || "pending").toLowerCase();
  const styles = {
    completed: "bg-slate-100 text-slate-700 border-slate-200",
    in_progress: "bg-emerald-50 text-emerald-700 border-emerald-200",
    initiated: "bg-sky-50 text-sky-700 border-sky-200",
    ringing: "bg-amber-50 text-amber-700 border-amber-200",
    no_answer: "bg-slate-50 text-slate-500 border-slate-200",
    busy: "bg-amber-50 text-amber-700 border-amber-200",
    failed: "bg-rose-50 text-rose-700 border-rose-200",
    pending: "bg-white text-slate-500 border-[#E5E7EB]",
  };
  const label = s.replace("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${
        styles[s] || styles.pending
      }`}
    >
      {label}
    </span>
  );
}

export default function CallLogs({ leads, onSelectLead, selectedLeadId }) {
  const calledLeads = leads.filter(
    (l) =>
      (l.call_status && l.call_status !== "pending") ||
      l.call_duration_sec > 0 ||
      Boolean(l.call_summary) ||
      Boolean(l.call_transcript)
  );

  return (
    <div className="rounded-xl border border-[#E5E7EB] bg-white">
      <div className="flex items-center justify-between border-b border-[#E5E7EB] px-4 py-3.5">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">Call History</h2>
          <p className="text-xs text-slate-500">
            Click any call row to inspect the full transcript and demo slot details.
          </p>
        </div>
        <span className="rounded-full border border-[#E5E7EB] bg-[#FAFAFA] px-2.5 py-0.5 text-xs font-medium text-slate-600">
          {calledLeads.length} logged
        </span>
      </div>

      {calledLeads.length === 0 ? (
        <div className="px-4 py-16 text-center">
          <PhoneOff className="mx-auto h-6 w-6 text-slate-300" />
          <p className="mt-2 text-sm font-medium text-slate-900">No calls recorded yet</p>
          <p className="mt-1 text-xs text-slate-500">
            Trigger an outbound call from the Leads tab to populate call logs,
            summaries, and transcripts.
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[900px] border-collapse text-left">
            <thead>
              <tr className="border-b border-[#E5E7EB] bg-[#FAFAFA] text-[11px] font-medium uppercase tracking-wider text-slate-500">
                <th className="px-4 py-3">Project / Contact</th>
                <th className="px-4 py-3">Call Status</th>
                <th className="px-4 py-3">Duration</th>
                <th className="px-4 py-3">Interest</th>
                <th className="px-4 py-3">WhatsApp</th>
                <th className="px-4 py-3">Summary</th>
                <th className="px-4 py-3 text-right">Transcript</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E5E7EB] text-sm">
              {calledLeads.map((lead) => {
                const isSelected = selectedLeadId === lead.id;
                return (
                  <tr
                    key={lead.id}
                    onClick={() => onSelectLead(lead)}
                    className={`cursor-pointer transition ${
                      isSelected ? "bg-slate-50" : "hover:bg-[#FAFAFA]"
                    }`}
                  >
                    <td className="px-4 py-3.5">
                      <div className="font-medium text-slate-900">
                        {lead.project_name}
                      </div>
                      <div className="mt-0.5 text-xs text-slate-500">
                        {lead.decision_maker_name || lead.contact_name || "Unknown"} ·{" "}
                        <span className="font-mono">{lead.phone}</span>
                      </div>
                    </td>
                    <td className="px-4 py-3.5">
                      <CallStatusPill status={lead.call_status} />
                    </td>
                    <td className="px-4 py-3.5">
                      <span className="inline-flex items-center gap-1 font-mono text-xs text-slate-700">
                        <Clock className="h-3 w-3 text-slate-400" />
                        {formatDuration(lead.call_duration_sec)}
                      </span>
                    </td>
                    <td className="px-4 py-3.5">
                      <StatusBadge status={lead.interest_level} />
                    </td>
                    <td className="px-4 py-3.5">
                      {lead.whatsapp_sent ? (
                        <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700">
                          <CheckCircle2 className="h-3 w-3" />
                          Sent
                        </span>
                      ) : (
                        <span className="text-xs text-slate-400">—</span>
                      )}
                    </td>
                    <td className="max-w-xs px-4 py-3.5">
                      <p className="line-clamp-2 text-xs text-slate-600">
                        {lead.call_summary || "No summary generated yet."}
                      </p>
                    </td>
                    <td className="px-4 py-3.5 text-right">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelectLead(lead);
                        }}
                        className="inline-flex items-center gap-1 rounded-lg border border-[#E5E7EB] bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        <FileText className="h-3.5 w-3.5" />
                        Inspect
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
