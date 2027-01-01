import { useState, type FormEvent } from "react";
import { ArrowRight, Plus, SlidersHorizontal, X } from "lucide-react";

import type { HITLPlanDecision, ResearchPlan } from "../types";

interface HitlPlanModalProps {
  plan: ResearchPlan;
  message: string;
  submitting: boolean;
  onDecision: (decision: HITLPlanDecision) => void;
}

export function HitlPlanModal({
  plan,
  message,
  submitting,
  onDecision,
}: HitlPlanModalProps) {
  const [peers, setPeers] = useState<string[]>(plan.peers);
  const [peerInput, setPeerInput] = useState("");
  const [customQuestion, setCustomQuestion] = useState(plan.custom_question ?? "");
  const [peerError, setPeerError] = useState<string | null>(null);

  const peersChanged =
    peers.length !== plan.peers.length || peers.some((p, i) => p !== plan.peers[i]);

  const handleAddPeer = (e?: FormEvent) => {
    e?.preventDefault();
    const cleaned = peerInput.trim().toUpperCase();
    if (!cleaned) return;
    if (!/^[A-Z0-9][A-Z0-9.-]{0,11}$/.test(cleaned)) {
      setPeerError("Enter a valid ticker symbol (e.g. AMD, TSM, BRK.B).");
      return;
    }
    if (cleaned === plan.ticker) {
      setPeerError(`${cleaned} is already the target company.`);
      return;
    }
    if (peers.includes(cleaned)) {
      setPeerError(`${cleaned} is already included.`);
      return;
    }
    setPeers([...peers, cleaned]);
    setPeerInput("");
    setPeerError(null);
  };

  const handleApproveOrEdit = () => {
    const trimmedQ = customQuestion.trim() || null;
    if (peersChanged) {
      onDecision({ action: "edit", peers, custom_question: trimmedQ });
    } else {
      onDecision({ action: "approve", custom_question: trimmedQ });
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-stone-950/55 p-4 backdrop-blur-sm">
      <div className="w-full max-w-xl overflow-hidden rounded-2xl border border-stone-200 bg-white shadow-2xl">
        {/* Editorial Header */}
        <div className="border-b border-stone-200/80 bg-[#FAF9F6] px-6 py-5">
          <div className="flex items-start justify-between gap-4">
            <div>
              <div className="inline-flex items-center gap-1.5 rounded-full bg-teal-50 px-2.5 py-0.5 text-[11px] font-semibold text-teal-800 ring-1 ring-teal-200">
                <SlidersHorizontal className="h-3 w-3" />
                Human-in-the-Loop Checkpoint
              </div>
              <h3 className="font-serif-editorial mt-2 text-2xl font-semibold tracking-tight text-stone-900">
                Confirm Research Scope for{" "}
                <span className="font-mono text-xl text-teal-700">{plan.ticker}</span>
              </h3>
              <p className="mt-1 text-xs text-stone-500">{message}</p>
            </div>
          </div>
        </div>

        <div className="space-y-5 px-6 py-5">
          {/* Planned Focus Areas */}
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-stone-400">
              Research Agenda
            </div>
            <ol className="mt-2.5 space-y-2 rounded-xl border border-stone-200/80 bg-[#FAF9F6] p-3.5">
              {plan.focus_areas.map((area, i) => (
                <li key={i} className="flex items-start gap-2.5 text-xs leading-relaxed text-stone-700">
                  <span className="font-mono text-[11px] font-semibold text-teal-700">
                    0{i + 1}
                  </span>
                  <span>{area}</span>
                </li>
              ))}
            </ol>
          </div>

          {/* Peer Benchmark Editor */}
          <div>
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-semibold uppercase tracking-[0.12em] text-stone-400">
                Peer Benchmark Set ({peers.length})
              </span>
              {peersChanged && (
                <span className="text-[11px] font-medium text-teal-700">
                  Modified — will re-fetch peer medians
                </span>
              )}
            </div>

            <div className="mt-2.5 flex flex-wrap gap-2">
              {peers.map((peer) => (
                <span
                  key={peer}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-stone-200 bg-stone-50 px-2.5 py-1.5 font-mono text-xs font-semibold text-stone-800 shadow-2xs"
                >
                  {peer}
                  <button
                    type="button"
                    onClick={() => setPeers(peers.filter((p) => p !== peer))}
                    className="rounded p-0.5 text-stone-400 transition hover:bg-rose-50 hover:text-rose-600"
                    aria-label={`Remove ${peer}`}
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
              {peers.length === 0 && (
                <span className="text-xs italic text-stone-400">
                  No peers selected — analysis will run standalone.
                </span>
              )}
            </div>

            <form onSubmit={handleAddPeer} className="mt-3 flex gap-2">
              <input
                type="text"
                value={peerInput}
                onChange={(e) => {
                  setPeerInput(e.target.value);
                  setPeerError(null);
                }}
                placeholder="Add competitor ticker (e.g. TSM, AVGO)"
                className="flex-1 rounded-xl border border-stone-200 bg-white px-3.5 py-2 font-mono text-xs text-stone-900 placeholder-stone-400 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-600/15"
              />
              <button
                type="submit"
                className="inline-flex items-center gap-1 rounded-xl border border-stone-200 bg-stone-50 px-3.5 py-2 text-xs font-semibold text-stone-700 transition hover:bg-stone-100"
              >
                <Plus className="h-3.5 w-3.5" />
                Add
              </button>
            </form>
            {peerError && <p className="mt-1.5 text-xs text-rose-600">{peerError}</p>}
          </div>

          {/* Optional Custom Question */}
          <div>
            <label
              htmlFor="hitl-question"
              className="text-[11px] font-semibold uppercase tracking-[0.12em] text-stone-400"
            >
              Specific Question for Analysts (Optional)
            </label>
            <input
              id="hitl-question"
              type="text"
              value={customQuestion}
              onChange={(e) => setCustomQuestion(e.target.value)}
              placeholder="e.g. How resilient are data center margins if hyperscaler capex slows?"
              className="mt-2 w-full rounded-xl border border-stone-200 bg-white px-3.5 py-2.5 text-sm text-stone-900 placeholder-stone-400 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-600/15"
            />
          </div>
        </div>

        {/* Footer Actions */}
        <div className="flex items-center justify-between border-t border-stone-200/80 bg-[#FAF9F6] px-6 py-4">
          <button
            type="button"
            disabled={submitting}
            onClick={() => onDecision({ action: "cancel" })}
            className="rounded-xl px-3.5 py-2 text-xs font-semibold text-stone-500 transition hover:bg-rose-50 hover:text-rose-700 disabled:opacity-50"
          >
            Cancel Analysis
          </button>
          <button
            type="button"
            disabled={submitting}
            onClick={handleApproveOrEdit}
            className="inline-flex items-center gap-2 rounded-xl bg-[#0F1419] px-5 py-2.5 text-xs font-semibold text-white shadow-sm transition hover:bg-teal-800 disabled:opacity-50"
          >
            {peersChanged ? "Save Peers & Launch Agents" : "Approve & Launch Agents"}
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}
