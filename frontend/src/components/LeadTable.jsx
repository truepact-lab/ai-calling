import { useMemo, useRef, useState } from "react";
import {
  CheckCircle2,
  Loader2,
  PhoneCall,
  PhoneForwarded,
  Search,
  Upload,
} from "lucide-react";

const STATUS_FILTERS = [
  { key: "all", label: "All" },
  { key: "new", label: "New" },
  { key: "hot", label: "Hot" },
  { key: "warm", label: "Warm" },
  { key: "callback", label: "Callback" },
  { key: "not_interested", label: "Not Interested" },
  { key: "dnd", label: "DND" },
];

export function StatusBadge({ status }) {
  const normalized = (status || "new").toLowerCase();
  const map = {
    hot: {
      label: "Hot",
      cls: "bg-emerald-50 text-emerald-700 border-emerald-200",
    },
    warm: {
      label: "Warm",
      cls: "bg-amber-50 text-amber-700 border-amber-200",
    },
    callback: {
      label: "Callback",
      cls: "bg-sky-50 text-sky-700 border-sky-200",
    },
    not_interested: {
      label: "Not Interested",
      cls: "bg-slate-100 text-slate-600 border-slate-200",
    },
    dnd: {
      label: "DND",
      cls: "bg-rose-50 text-rose-700 border-rose-200",
    },
    new: {
      label: "New",
      cls: "bg-white text-slate-600 border-[#E5E7EB]",
    },
  };
  const cfg = map[normalized] || map.new;
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${cfg.cls}`}
    >
      {cfg.label}
    </span>
  );
}

export default function LeadTable({
  leads,
  loading,
  statusFilter,
  onStatusFilterChange,
  searchQuery,
  onSearchQueryChange,
  onUploadCSV,
  uploadingCSV,
  onCallLead,
  onBulkDial,
  callingLeadId,
  bulkDialState,
  onSelectLead,
  selectedLeadId,
}) {
  const fileInputRef = useRef(null);
  const [checkedIds, setCheckedIds] = useState(new Set());

  const callableLeads = useMemo(
    () => leads.filter((l) => l.interest_level !== "dnd"),
    [leads]
  );

  const allChecked =
    callableLeads.length > 0 && callableLeads.every((l) => checkedIds.has(l.id));

  const toggleAll = () => {
    if (allChecked) {
      setCheckedIds(new Set());
    } else {
      setCheckedIds(new Set(callableLeads.map((l) => l.id)));
    }
  };

  const toggleOne = (id, event) => {
    event.stopPropagation();
    setCheckedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleBulkClick = () => {
    const targets = leads.filter(
      (l) => checkedIds.has(l.id) && l.interest_level !== "dnd"
    );
    if (targets.length > 0) {
      onBulkDial(targets);
      setCheckedIds(new Set());
    }
  };

  const handleFileChange = (event) => {
    const file = event.target.files?.[0];
    if (file) {
      onUploadCSV(file);
    }
    event.target.value = "";
  };

  return (
    <div className="rounded-xl border border-[#E5E7EB] bg-white">
      {/* Toolbar */}
      <div className="flex flex-col gap-3 border-b border-[#E5E7EB] p-4 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap items-center gap-1.5">
          {STATUS_FILTERS.map((f) => {
            const active = statusFilter === f.key;
            return (
              <button
                key={f.key}
                type="button"
                onClick={() => onStatusFilterChange(f.key)}
                className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                  active
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-[#E5E7EB] bg-white text-slate-600 hover:bg-slate-50"
                }`}
              >
                {f.label}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative flex-1 sm:w-60 sm:flex-none">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => onSearchQueryChange(e.target.value)}
              placeholder="Search project, builder, location..."
              className="w-full rounded-lg border border-[#E5E7EB] bg-white py-1.5 pl-8 pr-3 text-xs text-slate-900 placeholder:text-slate-400 focus:border-slate-400 focus:outline-none"
            />
          </div>

          <input
            ref={fileInputRef}
            type="file"
            accept=".csv"
            className="hidden"
            onChange={handleFileChange}
          />
          <button
            type="button"
            disabled={uploadingCSV}
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#E5E7EB] bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-60"
          >
            {uploadingCSV ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Upload className="h-3.5 w-3.5" />
            )}
            Upload CSV
          </button>

          <button
            type="button"
            disabled={checkedIds.size === 0 || bulkDialState.running}
            onClick={handleBulkClick}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {bulkDialState.running ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <PhoneForwarded className="h-3.5 w-3.5" />
            )}
            {bulkDialState.running
              ? `Dialing ${bulkDialState.current}/${bulkDialState.total}`
              : `Bulk Dial${checkedIds.size > 0 ? ` (${checkedIds.size})` : ""}`}
          </button>
        </div>
      </div>

      {/* Table */}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[920px] border-collapse text-left">
          <thead>
            <tr className="border-b border-[#E5E7EB] bg-[#FAFAFA] text-[11px] font-medium uppercase tracking-wider text-slate-500">
              <th className="w-10 px-4 py-3">
                <input
                  type="checkbox"
                  checked={allChecked}
                  onChange={toggleAll}
                  aria-label="Select all callable leads"
                  className="h-3.5 w-3.5 rounded border-slate-300 accent-slate-900"
                />
              </th>
              <th className="px-4 py-3">Project Name</th>
              <th className="px-4 py-3">Builder</th>
              <th className="px-4 py-3">Location</th>
              <th className="px-4 py-3">Phone</th>
              <th className="px-4 py-3">Decision Maker</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3">WhatsApp Sent</th>
              <th className="px-4 py-3 text-right">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#E5E7EB] text-sm">
            {loading ? (
              <tr>
                <td colSpan={9} className="px-4 py-14 text-center text-xs text-slate-500">
                  <div className="inline-flex items-center gap-2">
                    <Loader2 className="h-4 w-4 animate-spin text-slate-400" />
                    Loading Hyderabad builder leads...
                  </div>
                </td>
              </tr>
            ) : leads.length === 0 ? (
              <tr>
                <td colSpan={9} className="px-4 py-14 text-center">
                  <p className="text-sm font-medium text-slate-900">No leads found</p>
                  <p className="mt-1 text-xs text-slate-500">
                    Upload a CSV (columns: project_name, builder_name, location,
                    contact_name, phone) or add a lead to begin dialing.
                  </p>
                </td>
              </tr>
            ) : (
              leads.map((lead) => {
                const isDnd = lead.interest_level === "dnd";
                const isCalling = callingLeadId === lead.id;
                const isSelected = selectedLeadId === lead.id;
                return (
                  <tr
                    key={lead.id}
                    onClick={() => onSelectLead(lead)}
                    className={`cursor-pointer transition ${
                      isSelected ? "bg-slate-50" : "hover:bg-[#FAFAFA]"
                    }`}
                  >
                    <td className="px-4 py-3.5" onClick={(e) => e.stopPropagation()}>
                      <input
                        type="checkbox"
                        disabled={isDnd}
                        checked={checkedIds.has(lead.id)}
                        onChange={(e) => toggleOne(lead.id, e)}
                        aria-label={`Select ${lead.project_name}`}
                        className="h-3.5 w-3.5 rounded border-slate-300 accent-slate-900 disabled:opacity-40"
                      />
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="font-medium text-slate-900">
                        {lead.project_name}
                      </div>
                      {lead.demo_slot && (
                        <div className="mt-0.5 text-xs text-emerald-700">
                          Demo: {lead.demo_slot}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-600">
                      {lead.builder_name || "—"}
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-600">
                      {lead.location || "Hyderabad"}
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs text-slate-700">
                      {lead.phone}
                    </td>
                    <td className="px-4 py-3.5 text-xs">
                      <div className="font-medium text-slate-800">
                        {lead.decision_maker_name || lead.contact_name || "—"}
                      </div>
                      {lead.email && (
                        <div className="mt-0.5 text-[11px] text-slate-400">
                          {lead.email}
                        </div>
                      )}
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
                        <span className="inline-flex items-center rounded-full border border-[#E5E7EB] bg-slate-50 px-2.5 py-0.5 text-xs font-medium text-slate-500">
                          Pending
                        </span>
                      )}
                    </td>
                    <td
                      className="px-4 py-3.5 text-right"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <button
                        type="button"
                        disabled={isDnd || isCalling}
                        onClick={() => onCallLead(lead)}
                        className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                          isDnd
                            ? "cursor-not-allowed border-[#E5E7EB] bg-slate-50 text-slate-400"
                            : "border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
                        }`}
                      >
                        {isCalling ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <PhoneCall className="h-3.5 w-3.5" />
                        )}
                        {isDnd ? "DND" : isCalling ? "Dialing..." : "Call Now"}
                      </button>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
