import { useEffect, useRef } from "react";
import { Mic, Phone, Radio, X } from "lucide-react";

export default function LiveCallModal({ open, session, interimText, onClose }) {
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [session?.transcript?.length, interimText]);

  if (!open || !session) return null;

  const isLive = session.status === "in_progress" || session.status === "initiated";
  const entries = session.transcript || [];

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/30 p-4 backdrop-blur-[1px]">
      <div className="flex max-h-[85vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-[#E5E7EB] bg-white shadow-xl">
        {/* Header */}
        <div className="flex items-start justify-between border-b border-[#E5E7EB] px-5 py-4">
          <div className="flex items-center gap-3">
            <div
              className={`flex h-10 w-10 items-center justify-center rounded-full border ${
                isLive
                  ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                  : "border-[#E5E7EB] bg-slate-50 text-slate-500"
              }`}
            >
              <Phone className={`h-4 w-4 ${isLive ? "animate-pulse" : ""}`} />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-sm font-semibold text-slate-900">
                  {session.project_name || "Active Call"}
                </h3>
                <span
                  className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                    isLive
                      ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                      : "border-slate-200 bg-slate-100 text-slate-600"
                  }`}
                >
                  <Radio className="h-3 w-3" />
                  {isLive ? "Live" : session.status || "Completed"}
                </span>
              </div>
              <p className="mt-0.5 text-xs text-slate-500">
                {session.contact_name || "Sales / Marketing Team"} ·{" "}
                <span className="font-mono">{session.phone || "—"}</span>
                {session.stt_provider ? ` · STT: ${session.stt_provider}` : ""}
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
            aria-label="Close live call monitor"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Live Transcript Preview */}
        <div className="flex-1 space-y-3 overflow-y-auto bg-[#FAFAFA] p-5">
          {entries.length === 0 ? (
            <div className="rounded-xl border border-dashed border-[#E5E7EB] bg-white px-4 py-10 text-center">
              <Mic className="mx-auto h-5 w-5 text-slate-300" />
              <p className="mt-2 text-xs font-medium text-slate-700">
                Waiting for live call audio stream...
              </p>
              <p className="mt-1 text-[11px] text-slate-400">
                Real-time turns from Deepgram STT and TRUEPACT AI (Gemini Flash) will
                appear here automatically.
              </p>
            </div>
          ) : (
            entries.map((entry, idx) => {
              const isAgent = entry.role === "assistant";
              const isTool = entry.role === "tool";
              if (isTool) {
                return (
                  <div key={idx} className="flex justify-center">
                    <span className="rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-[11px] font-medium text-emerald-800">
                      {entry.text}
                    </span>
                  </div>
                );
              }
              return (
                <div
                  key={idx}
                  className={`flex flex-col ${isAgent ? "items-start" : "items-end"}`}
                >
                  <span className="mb-1 text-[10px] font-medium uppercase tracking-wider text-slate-400">
                    {isAgent ? "TRUEPACT AI" : "Caller"}
                  </span>
                  <div
                    className={`max-w-[82%] rounded-2xl border px-3.5 py-2.5 text-xs leading-relaxed ${
                      isAgent
                        ? "border-[#E5E7EB] bg-white text-slate-800"
                        : "border-slate-900 bg-slate-900 text-white"
                    }`}
                  >
                    {entry.text}
                  </div>
                </div>
              );
            })
          )}

          {interimText && (
            <div className="flex flex-col items-end">
              <span className="mb-1 text-[10px] font-medium uppercase tracking-wider text-slate-400">
                Caller (listening...)
              </span>
              <div className="max-w-[82%] rounded-2xl border border-dashed border-slate-300 bg-white px-3.5 py-2 text-xs italic text-slate-500">
                {interimText}
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between border-t border-[#E5E7EB] bg-white px-5 py-3">
          <span className="text-[11px] text-slate-500">
            Pitching 3D demo:{" "}
            <a
              href="https://3d-sample-realestate.vercel.app/"
              target="_blank"
              rel="noreferrer"
              className="font-medium text-slate-700 underline decoration-slate-300 underline-offset-2"
            >
              3d-sample-realestate.vercel.app
            </a>
          </span>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-[#E5E7EB] bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            Hide Monitor
          </button>
        </div>
      </div>
    </div>
  );
}
