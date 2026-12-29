import { useState, type FormEvent } from "react";
import axios from "@/lib/axios";
import { GUEST_CONTACT_KEY } from "@/lib/guestSessionStorage";

const empty = { name: "", phone: "", email: "", consent: false };
const endpoint = "/api/customer/qr/contact/";

// The table session is shared, so each phone remembers only its own guest's details.
function readSavedContact(): typeof empty | null {
  try {
    const contact = JSON.parse(localStorage.getItem(GUEST_CONTACT_KEY) || "null");
    return contact?.name ? { ...empty, ...contact } : null;
  } catch {
    return null;
  }
}

export function QrGuestContact() {
  const [fields, setFields] = useState(() => readSavedContact() ?? empty);
  const [saved, setSaved] = useState(() => readSavedContact() !== null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await axios.post(endpoint, fields);
      localStorage.setItem(GUEST_CONTACT_KEY, JSON.stringify(fields));
      setSaved(true);
      setMessage("Contact details saved for this visit.");
    } catch {
      setMessage("Could not save contact details. Check the fields and try again.");
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    try {
      await axios.delete(endpoint);
      localStorage.removeItem(GUEST_CONTACT_KEY);
      setFields(empty);
      setSaved(false);
      setMessage("Contact details removed.");
    } catch {
      setMessage("Could not remove contact details. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return <details className="rounded-xl border border-border px-3 py-2 text-sm">
    <summary className="cursor-pointer font-semibold">Contact details <span className="font-normal text-muted-foreground">· Optional</span></summary>
    <form onSubmit={save} className="mt-2 space-y-2">
      <label className="block">Name<input required autoComplete="name" maxLength={100} value={fields.name}
        onChange={(event) => setFields({ ...fields, name: event.target.value })} className="mt-1 block w-full rounded-lg border p-2" /></label>
      <label className="block">Phone<input required type="tel" autoComplete="tel" maxLength={32} value={fields.phone}
        onChange={(event) => setFields({ ...fields, phone: event.target.value })} className="mt-1 block w-full rounded-lg border p-2" /></label>
      <label className="block">Email<input type="email" autoComplete="email" value={fields.email}
        onChange={(event) => setFields({ ...fields, email: event.target.value })} className="mt-1 block w-full rounded-lg border p-2" /></label>
      <label className="flex items-start gap-2"><input type="checkbox" required checked={fields.consent}
        onChange={(event) => setFields({ ...fields, consent: event.target.checked })} className="mt-1" />
        Allow the restaurant to use these details for this visit.
      </label>
      <div className="flex gap-3">
        <button disabled={busy} className="rounded-lg bg-primary px-3 py-1.5 font-semibold text-white" type="submit">Save details</button>
        {saved && <button disabled={busy} type="button" onClick={() => void remove()} className="underline">Remove</button>}
      </div>
      {message && <p role="status" className="text-muted-foreground">{message}</p>}
    </form>
  </details>;
}
