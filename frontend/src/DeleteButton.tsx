import { Trash2 } from "lucide-react";
import { useState } from "react";

/** Deletes on the second click, so a slip does not lose anything. */
export function DeleteButton({ label, onDelete }: { label: string; onDelete: () => void }) {
  const [armed, setArmed] = useState(false);
  return (
    <button
      className={armed ? "delete armed" : "delete"}
      aria-label={armed ? `Confirm deleting ${label}` : `Delete ${label}`}
      onClick={() => (armed ? onDelete() : setArmed(true))}
      onBlur={() => setArmed(false)}
      onMouseLeave={() => setArmed(false)}
    >
      {armed ? "Delete?" : <Trash2 size={14} />}
    </button>
  );
}
