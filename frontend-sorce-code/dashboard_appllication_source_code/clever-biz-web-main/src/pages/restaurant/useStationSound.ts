import { useCallback, useEffect, useRef, useState } from "react";
import type { Ticket } from "./tableService";

type Tone = "arrival" | "ready" | "warning";
const notes: Record<Tone, number[]> = { arrival: [660, 880], ready: [784, 1047], warning: [440, 440] };

export function useStationSound(tickets: Ticket[] | undefined, now: number) {
  const [enabled, setEnabled] = useState(false);
  const [activated, setActivated] = useState(false);
  const [volume, setVolume] = useState(() => {
    const saved = Number(localStorage.getItem("service-kds-volume") ?? "65");
    return Number.isFinite(saved) ? Math.max(0, Math.min(100, saved)) : 65;
  });
  const context = useRef<AudioContext | null>(null);
  const observed = useRef<{ arrived: Set<string>; warning: Set<string> } | null>(null);

  useEffect(() => () => { void context.current?.close(); }, []);
  useEffect(() => { localStorage.setItem("service-kds-volume", String(volume)); }, [volume]);

  const play = useCallback((tone: Tone) => {
    const audio = context.current;
    if (!enabled || !volume || audio?.state !== "running") return;
    notes[tone].forEach((frequency, index) => {
      const start = audio.currentTime + index * 0.15;
      const oscillator = audio.createOscillator();
      const gain = audio.createGain();
      oscillator.frequency.value = frequency;
      gain.gain.setValueAtTime(volume / 500, start);
      gain.gain.exponentialRampToValueAtTime(0.001, start + 0.12);
      oscillator.connect(gain).connect(audio.destination);
      oscillator.start(start);
      oscillator.stop(start + 0.13);
    });
  }, [enabled, volume]);

  useEffect(() => {
    if (!tickets) return;
    const arrived = new Set(tickets.map(({ id }) => id));
    const warning = new Set(tickets.flatMap((ticket) => {
      const stageStart = ticket.status === "ready" ? ticket.readyAt
        : ticket.status === "preparing" ? (ticket.preparingSince ?? ticket.updatedAt) : ticket.sentAt;
      const minutes = (now - Date.parse(stageStart ?? ticket.createdAt)) / 60_000;
      const grade = minutes >= 15 ? "late" : minutes >= 10 ? "slow" : null;
      return grade ? [`${ticket.id}:${ticket.status}:${grade}`] : [];
    }));
    const previous = observed.current;
    observed.current = { arrived, warning };
    if (!previous || !enabled || !volume) return;
    const fresh = tickets.filter((ticket) => ticket.status === "pending" && !previous.arrived.has(ticket.id));
    if (fresh.length) {
      play("arrival");
      if ("speechSynthesis" in window) {
        fresh.forEach((ticket) => {
          const table = ticket.tableName || `Table ${ticket.tableNumber ?? ""}`.trim();
          const message = new SpeechSynthesisUtterance(`${table} has a new ${ticket.stationId === "bar" ? "bar " : ""}order.`);
          message.volume = volume / 100;
          window.speechSynthesis.speak(message);
        });
      }
    } else if ([...warning].some((key) => !previous.warning.has(key))) {
      play("warning");
    }
  }, [tickets, now, enabled, volume, play]);

  async function toggle() {
    if (enabled) {
      setEnabled(false);
      if ("speechSynthesis" in window) window.speechSynthesis.cancel();
      return;
    }
    try {
      const audio = context.current ?? new AudioContext();
      context.current = audio;
      await audio.resume();
      setActivated(true);
      setEnabled(true);
    } catch {
      setEnabled(false);
    }
  }

  return { enabled, activated, volume, setVolume, play, toggle };
}
