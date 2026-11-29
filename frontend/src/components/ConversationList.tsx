import type { ConversationSummary } from "../lib/api";
import { clockTime } from "../lib/format";
import { Drawer } from "./Drawer";

interface Props {
  open: boolean;
  conversations: ConversationSummary[];
  currentId: string | null;
  onSelect: (id: string) => void;
  onNew: () => void;
  onClose: () => void;
}

const IST_MS = 5.5 * 3600 * 1000;
const istDay = (iso: string) => new Date(Date.parse(iso) + IST_MS).toISOString().slice(0, 10);

function groupOf(iso: string, today: string, yesterday: string): string {
  const day = istDay(iso);
  if (day === today) return "Today";
  if (day === yesterday) return "Yesterday";
  return "Earlier";
}

/** Conversation history (left side): grouped Today / Yesterday / Earlier, newest first, titled by the first sentence. */
export function ConversationList({ open, conversations, currentId, onSelect, onNew, onClose }: Props) {
  const now = Date.now();
  const today = new Date(now + IST_MS).toISOString().slice(0, 10);
  const yesterday = new Date(now + IST_MS - 86_400_000).toISOString().slice(0, 10);
  const groups = new Map<string, ConversationSummary[]>();
  for (const c of conversations) {
    const g = groupOf(c.last_activity_at, today, yesterday);
    groups.set(g, [...(groups.get(g) ?? []), c]);
  }

  return (
    <Drawer
      open={open}
      side="left"
      title="Conversations"
      label="Conversation history"
      onClose={onClose}
      header={
        <div className="px-4">
          <button className="btn-primary w-full" onClick={onNew}>
            + New conversation
          </button>
        </div>
      }
    >
      {conversations.length === 0 && (
        <p className="py-8 text-center text-sm text-muted">No conversations yet. Tap the mic and speak.</p>
      )}
      {["Today", "Yesterday", "Earlier"].map((group) =>
        groups.get(group)?.length ? (
          <div key={group} className="mb-4">
            <div className="label mb-1.5">{group}</div>
            <ul className="space-y-1">
              {groups.get(group)!.map((c) => (
                <li key={c.id}>
                  <button
                    onClick={() => onSelect(c.id)}
                    aria-current={c.id === currentId}
                    className={`w-full rounded-xl px-3 py-2 text-left transition ${
                      c.id === currentId ? "bg-accent-soft" : "hover:bg-surface-2"
                    }`}
                  >
                    <div className="truncate text-sm font-semibold">{c.title ?? "Conversation"}</div>
                    <div className="text-[11px] text-muted">
                      {clockTime(c.last_activity_at)}
                      {" · "}
                      {Math.ceil(c.message_count / 2)} {Math.ceil(c.message_count / 2) === 1 ? "baat" : "baatein"}
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : null,
      )}
    </Drawer>
  );
}
