import { Brain } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type Memory as Item } from "./api";
import { DeleteButton } from "./DeleteButton";

const EXAMPLES = [
  "Remember that I am a beginner, so explain things simply",
  "From now on, give me short answers",
  "Always answer me in Hindi",
];

type Props = { onTry: (message: string) => void; onError: (e: unknown) => void };

/** What the assistant remembers about the user, which they can check and delete. */
export function Memory({ onTry, onError }: Props) {
  const [items, setItems] = useState<Item[] | null>(null);

  useEffect(() => {
    api.memories().then(setItems).catch(onError);
  }, [onError]);

  async function remove(id: number) {
    try {
      await api.deleteMemory(id);
      setItems((old) => old && old.filter((m) => m.id !== id));
    } catch (e) {
      onError(e);
    }
  }

  return (
    <main className="page">
      <div className="column">
        <h2>{items?.length ? "What I remember about you" : "Tell me how you like your answers"}</h2>
        <p>
          Say it once in any chat and I will keep to it in every chat. I only save lasting preferences
          and facts that you tell me, never what is in your documents.
        </p>
        {items && items.length > 0 && (
          <ul className="memories">
            {items.map((m) => (
              <li key={m.id}>
                <Brain size={18} aria-hidden />
                <span>{m.text}</span>
                <DeleteButton label={m.text} onDelete={() => remove(m.id)} />
              </li>
            ))}
          </ul>
        )}
        <h3>{items?.length ? "Add something" : "For example"}</h3>
        <ul className="prompts">
          {EXAMPLES.map((text) => <li key={text}><button onClick={() => onTry(text)}>{text}</button></li>)}
        </ul>
      </div>
    </main>
  );
}
