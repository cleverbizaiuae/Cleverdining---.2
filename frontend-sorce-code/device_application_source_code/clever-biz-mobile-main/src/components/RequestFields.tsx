import type { CartLineRequest } from "../context/cart-lines";

/** The guest's request as it will reach the kitchen. */
export function LineRequest({ line }: { line: CartLineRequest }) {
  if (line.allergy) {
    return (
      <p className="mt-0.5 whitespace-pre-wrap break-words text-xs text-red-600">
        <strong>{line.allergies ? "Allergy:" : "Allergy flagged"}</strong> {line.allergies}
      </p>
    );
  }
  return line.notes ? <p className="mt-0.5 whitespace-pre-wrap break-words text-xs text-muted-foreground">Note: {line.notes}</p> : null;
}

export function AllergyCheckbox({ checked, onChange }: { checked: boolean; onChange: (checked: boolean) => void }) {
  return (
    <label className="flex w-fit cursor-pointer items-center gap-2 py-1 text-xs font-medium text-foreground">
      <input
        type="checkbox"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
        className="h-4 w-4 accent-primary"
      />
      This is an allergy
    </label>
  );
}
