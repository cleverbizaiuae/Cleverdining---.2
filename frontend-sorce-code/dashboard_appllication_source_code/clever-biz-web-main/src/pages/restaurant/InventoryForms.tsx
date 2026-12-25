import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Plus, X } from "lucide-react";
import { dateText, moneyText, reasons, units, type Category, type Material, type Settings, type Supplier } from "./inventory";

export function InventoryDialog({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = ref.current;
    node?.showModal();
    return () => node?.close();
  }, []);
  return <dialog ref={ref} className="inventory-dialog" aria-labelledby="inventory-dialog-title"
    onCancel={(event) => { event.preventDefault(); close(); }}>
    <div className="inventory-dialog-shell">
      <header><h2 id="inventory-dialog-title">{title}</h2><button type="button" className="inventory-button inventory-icon" aria-label="Close" onClick={close}><X size={18} /></button></header>
      <div className="inventory-dialog-body">{children}</div>
    </div>
  </dialog>;
}

type Save = (values: Record<string, unknown>, repeat?: boolean) => void;
const optional = (value: FormDataEntryValue | null) => value ? String(value) : null;
const value = (data: FormData, name: string) => String(data.get(name) ?? "").trim();
export const inventoryField = "inventory-field";
export const inventoryPrimary = "inventory-button inventory-primary";

export function StockForm({ mode, materials, categories, manager, busy, material, save, repeat, waste }: {
  mode: "usage" | "add-stock" | "count"; materials: Material[]; categories: Category[]; manager: boolean; busy: boolean;
  material?: Material; save: Save; repeat?: boolean; waste?: boolean;
}) {
  const [category, setCategory] = useState(material?.categoryId ?? "");
  const [materialId, setMaterial] = useState(material?.id ?? "");
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState(mode === "add-stock" ? (manager ? "Opening stock" : "Delivery received") : waste ? "Wastage" : "");
  const chosen = materials.find(({ id }) => id === materialId);
  const available = materials.filter((item) => !category || item.categoryId === category);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const time = value(data, "recordedAt");
    const repeatRequested = (event.nativeEvent as SubmitEvent).submitter?.getAttribute("value") === "another";
    save({ ...(mode === "count" ? { countedQuantity: amount } : { quantity: amount }),
      ...(mode === "usage" ? { materialId } : {}), reason, note: value(data, "note"),
      ...(time ? { recordedAt: new Date(time).toISOString() } : {}),
      ...(mode === "add-stock" ? { expiryDate: optional(data.get("expiryDate")),
        ...(manager && value(data, "unitCost") ? { unitCost: value(data, "unitCost") } : {}) } : {}),
    }, repeatRequested);
  }

  return <form className="inventory-form" onSubmit={submit}>
    {!material && <>
      <label>Category<select aria-label="Category" className={inventoryField} value={category} onChange={(event) => { setCategory(event.target.value); setMaterial(""); }}>
        <option value="">All</option>{categories.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
      </select></label>
      <label>Material<select aria-label="Material" className={inventoryField} value={materialId} onChange={(event) => setMaterial(event.target.value)} required>
        <option value="">Choose material</option>{available.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
      </select></label>
      {!available.length && <p className="inventory-muted">No materials found in this category.</p>}
    </>}
    <label>{mode === "count" ? "Counted quantity" : "Quantity"}{chosen && ` (${chosen.unit})`}
      <input className={inventoryField} value={amount} type="number" inputMode="decimal" step=".0001" min={mode === "count" ? 0 : ".0001"} max="1000000000"
        onChange={(event) => setAmount(event.target.value)} required />
    </label>
    {mode === "usage" && <div className="inventory-keypad" aria-label="Quantity keypad">
      {["1", "2", "3", "4", "5", "6", "7", "8", "9", ".", "0", "⌫"].map((key) => <button key={key} type="button" className="inventory-button"
        aria-label={key === "⌫" ? "Delete digit" : undefined}
        onClick={() => setAmount((current) => key === "⌫" ? current.slice(0, -1) : key === "." && current.includes(".") ? current : current + key)}>{key}</button>)}
      <button type="button" className="inventory-button inventory-keypad-clear" onClick={() => setAmount("")}>Clear amount</button>
    </div>}
    <label>Reason{mode === "usage" ? <select aria-label="Reason" className={inventoryField} value={reason} onChange={(event) => setReason(event.target.value)} required>
      <option value="">Choose reason</option>{reasons.map((item) => <option key={item}>{item}</option>)}
    </select> : <input className={inventoryField} value={reason} onChange={(event) => setReason(event.target.value)} minLength={2} maxLength={100} required />}</label>
    {mode === "add-stock" && <div className="inventory-fields">
      {manager && <label>Unit cost<input name="unitCost" type="number" min="0" step=".0001" className={inventoryField} /></label>}
      <label>Expiry date<input type="date" name="expiryDate" className={inventoryField} /></label>
    </div>}
    {manager && <label>Recorded date and time<input className={inventoryField} name="recordedAt" type="datetime-local" /></label>}
    <label>Note<textarea maxLength={2000} className={inventoryField} name="note" rows={2} /></label>
    <div className="inventory-actions">
      <button className={inventoryPrimary} disabled={busy || !chosen || !reason || !amount}>Save</button>
      {repeat && <button className="inventory-button" value="another" disabled={busy || !chosen || !reason || !amount}>Save and add another</button>}
    </div>
  </form>;
}

export function MaterialForm({ material, categories, suppliers, busy, save }: {
  material?: Material; categories: Category[]; suppliers: Supplier[]; busy: boolean; save: Save;
}) {
  const [image, setImage] = useState(material?.image ?? "");
  const [imageError, setImageError] = useState("");
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    save({ name: value(data, "name"), categoryId: value(data, "categoryId"), unit: value(data, "unit"), image,
      minimumQuantity: value(data, "minimumQuantity") || "0", shelfLifeDays: optional(data.get("shelfLifeDays")),
      preferredSupplierId: optional(data.get("preferredSupplierId")),
      ...(!material ? { initialQuantity: value(data, "initialQuantity") || "0", initialUnitCost: optional(data.get("initialUnitCost")),
        initialExpiryDate: optional(data.get("initialExpiryDate")) } : {}),
    });
  }
  return <form className="inventory-form" onSubmit={submit}>
    {!categories.length && <p role="status">Add a category in Settings before creating a material.</p>}
    <label>Material name<input name="name" defaultValue={material?.name} maxLength={120} required className={inventoryField} /></label>
    <div className="inventory-fields">
      <label>Category<select aria-label="Category" name="categoryId" defaultValue={material?.categoryId} className={inventoryField} required>
        {categories.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
      </select></label>
      <label>Unit<select aria-label="Unit" name="unit" defaultValue={material?.unit ?? "kg"} className={inventoryField}>{units.map((unit) => <option key={unit}>{unit}</option>)}</select></label>
      <label>Minimum quantity<input type="number" name="minimumQuantity" className={inventoryField} min="0" step=".0001" defaultValue={material?.minimumQuantity ?? "0"} /></label>
      <label>Shelf life (days)<input type="number" name="shelfLifeDays" className={inventoryField} min="0" max="3650" defaultValue={material?.shelfLifeDays ?? ""} /></label>
    </div>
    <label>Preferred supplier<select aria-label="Preferred supplier" className={inventoryField} name="preferredSupplierId" defaultValue={material?.preferredSupplierId ?? ""}>
      <option value="">Choose later</option>{suppliers.map((supplier) => <option key={supplier.id} value={supplier.id}>{supplier.name}</option>)}
    </select></label>
    <label>Photo<input type="file" accept="image/png,image/jpeg,image/webp" className={inventoryField} onChange={(event) => {
      const file = event.target.files?.[0];
      if (!file) return;
      if (file.size > 2000000 || !["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
        setImageError("Choose a PNG, JPEG, or WebP image under 2 MB.");
        return;
      }
      setImageError("");
      const reader = new FileReader();
      reader.onload = () => setImage(String(reader.result || ""));
      reader.readAsDataURL(file);
    }} /></label>
    {imageError && <p role="alert" className="inventory-error">{imageError}</p>}
    {image && <div className="inventory-actions"><img className="inventory-thumb" src={image} alt="Material preview" />
      <button type="button" className="inventory-button" onClick={() => setImage("")}>Remove photo</button></div>}
    {!material && <div className="inventory-fields">
      <label>Opening quantity<input type="number" name="initialQuantity" className={inventoryField} min="0" step=".0001" /></label>
      <label>Opening unit cost<input type="number" name="initialUnitCost" className={inventoryField} min="0" step=".0001" /></label>
      <label>Opening expiry date<input type="date" name="initialExpiryDate" className={inventoryField} /></label>
    </div>}
    <button className={inventoryPrimary} disabled={busy || !categories.length}>Save material</button>
  </form>;
}

export function PurchaseForm({ materials, suppliers, manager, busy, currency, save }: {
  materials: Material[]; suppliers: Supplier[]; manager: boolean; busy: boolean; currency?: string; save: Save;
}) {
  const emptyLine = () => ({ materialId: materials[0]?.id ?? "", quantity: "", unitPrice: "", expiryDate: "" });
  const [lines, setLines] = useState([emptyLine()]);
  const [tax, setTax] = useState("0");
  const [discount, setDiscount] = useState("0");
  const update = (index: number, key: keyof ReturnType<typeof emptyLine>, value: string) => setLines((current) =>
    current.map((line, row) => index === row ? { ...line, [key]: value } : line));
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const status = (event.nativeEvent as SubmitEvent).submitter?.getAttribute("value") === "draft" ? "draft" : "received";
    save({ status, note: value(data, "note"),
      ...(manager ? { supplierId: optional(data.get("supplier")), taxAmount: tax || "0", discountAmount: discount || "0" } : {}),
      lines: lines.map(({ materialId, quantity, unitPrice, expiryDate }) => ({ materialId, quantity,
        expiryDate: expiryDate || null, ...(manager ? { unitPrice: unitPrice || null } : {}) })),
    });
  }
  return <form className="inventory-form" onSubmit={submit}>
    {manager && <label>Supplier<select aria-label="Supplier" name="supplier" className={inventoryField}><option value="">Choose later</option>
      {suppliers.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}</select></label>}
    {lines.map((line, index) => <fieldset className="inventory-fields inventory-purchase-line" key={index}>
      <legend>Material {index + 1}</legend>
      <label>Material<select aria-label="Material" className={inventoryField} value={line.materialId} required onChange={(event) => update(index, "materialId", event.target.value)}>
        {materials.map((material) => <option key={material.id} value={material.id}>{material.name} ({material.unit})</option>)}
      </select></label>
      <label>Quantity<input className={inventoryField} type="number" min=".0001" step=".0001" required value={line.quantity}
        onChange={(event) => update(index, "quantity", event.target.value)} /></label>
      {manager && <label>Unit price<input className={inventoryField} type="number" min="0" step=".0001" value={line.unitPrice}
        onChange={(event) => update(index, "unitPrice", event.target.value)} /></label>}
      <label>Expiry date<input className={inventoryField} type="date" value={line.expiryDate} onChange={(event) => update(index, "expiryDate", event.target.value)} /></label>
      {lines.length > 1 && <button type="button" className="inventory-button" onClick={() => setLines(lines.filter((_, row) => row !== index))}>Remove line</button>}
    </fieldset>)}
    <button type="button" className="inventory-button" onClick={() => setLines([...lines, emptyLine()])} disabled={!materials.length || lines.length >= 100}>
      <Plus size={16} /> Add another material
    </button>
    {manager && <>
      <div className="inventory-fields">
        <label>Purchase tax<input type="number" min="0" step=".01" className={inventoryField} value={tax} onChange={(event) => setTax(event.target.value)} /></label>
        <label>Discount<input type="number" min="0" step=".01" className={inventoryField} value={discount} onChange={(event) => setDiscount(event.target.value)} /></label>
      </div>
      <strong>Estimated total {moneyText(Math.max(0, lines.reduce((sum, line) => sum + Number(line.quantity) * Number(line.unitPrice), 0)
        + Number(tax) - Number(discount)), currency)}</strong>
    </>}
    <label>Note<textarea name="note" rows={2} maxLength={2000} className={inventoryField} /></label>
    <div className="inventory-actions">
      {manager && <button className="inventory-button" value="draft" disabled={busy || !materials.length}>Save as draft</button>}
      <button className={inventoryPrimary} disabled={busy || !materials.length}>Add purchase</button>
    </div>
  </form>;
}

export function SupplierForm({ busy, taxLabel, save }: { busy: boolean; taxLabel: string; save: Save }) {
  const fields = [["name", "Supplier name"], ["contactPerson", "Contact person"], ["phone", "Phone"], ["email", "Email"],
    ["taxNumber", taxLabel], ["address", "Address"], ["notes", "Notes"]];
  return <form className="inventory-form" onSubmit={(event) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    save(Object.fromEntries(fields.map(([key]) => [key, value(data, key)])));
  }}>
    <div className="inventory-fields">{fields.map(([key, label]) => <label key={key}>{label}
      {key === "address" || key === "notes" ? <textarea className={inventoryField} name={key} rows={2} /> :
        <input className={inventoryField} name={key} type={key === "email" ? "email" : key === "phone" ? "tel" : "text"} required={key === "name"} />}
    </label>)}</div>
    <button className={inventoryPrimary} disabled={busy}>Save supplier</button>
  </form>;
}

const alertLabels = { out_of_stock: "Out of stock", low_stock: "Low stock", expiring: "Expiring", expired: "Expired",
  price_rise: "Price rise", usage_spike: "Usage spike", waste_summary: "Waste summary" };

export function SettingsForm({ settings, busy, save, editCategory }: {
  settings: Settings; busy: boolean; save: Save; editCategory: (item?: Category) => void;
}) {
  const [emails, setEmails] = useState(settings.alertEmails);
  const [email, setEmail] = useState("");
  const emailInput = useRef<HTMLInputElement>(null);
  return <form className="inventory-form" onSubmit={(event) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    save({ enabled: data.has("enabled"), expirySoonDays: Number(data.get("soon")), expiryWatchDays: Number(data.get("watch")),
      lowStockMode: value(data, "mode"), digestTime: value(data, "digest"), alertTypes: data.getAll("alerts"), alertEmails: emails });
  }}>
    <section className="inventory-panel"><h2>Inventory access</h2>
      <label className="inventory-check"><input name="enabled" type="checkbox" defaultChecked={settings.enabled} />Inventory enabled for this restaurant</label>
      <p className="inventory-muted">Disabling Inventory hides it from managers and chefs. Stock history is kept.</p>
    </section>
    <section className="inventory-panel"><h2>Stock alerts</h2>
      <div className="inventory-fields">
        <label>Use soon window (days)<input type="number" min="1" max="30" name="soon" defaultValue={settings.expirySoonDays} className={inventoryField} required /></label>
        <label>Watch window (days)<input type="number" min="8" max="90" name="watch" defaultValue={settings.expiryWatchDays} className={inventoryField} required /></label>
        <label>Low stock calculation<select aria-label="Low stock calculation" name="mode" className={inventoryField} defaultValue={settings.lowStockMode}><option value="minimum">Set minimum level</option><option value="average_usage">Average daily use</option></select></label>
        <label>Daily digest time<input type="time" name="digest" defaultValue={settings.digestTime} className={inventoryField} required /></label>
      </div>
      <div className="inventory-actions">{Object.entries(alertLabels).map(([key, label]) => <label className="inventory-check" key={key}>
        <input type="checkbox" name="alerts" value={key} defaultChecked={settings.alertTypes.includes(key)} />{label}
      </label>)}</div>
      <label>Alert recipient email<input type="email" ref={emailInput} className={inventoryField} value={email} onChange={(event) => setEmail(event.target.value)} /></label>
      <div className="inventory-actions"><button type="button" className="inventory-button" onClick={() => {
        if (emailInput.current?.reportValidity() && email.trim() && emails.length < 20) { setEmails([...new Set([...emails, email.trim()])]); setEmail(""); }
      }}>Add email</button><span className="inventory-muted">Email not connected</span></div>
      {emails.map((entry) => <div className="inventory-actions" key={entry}>{entry}<button type="button" className="inventory-button" onClick={() => setEmails(emails.filter((address) => address !== entry))}>Remove</button></div>)}
    </section>
    <section className="inventory-panel"><h2>Categories</h2><button type="button" className="inventory-button" onClick={() => editCategory()}>Add category</button>
      {settings.categories.map((entry) => <div className="inventory-actions" key={entry.id}>{entry.name}<button type="button" className="inventory-button" onClick={() => editCategory(entry)}>Rename</button></div>)}
    </section>
    <button className={inventoryPrimary} disabled={busy}>Save settings</button>
  </form>;
}

export function BatchTable({ batches, manager, currency }: { batches: { id: string; material: string; batchNumber: string; quantityReceived: string; quantityRemaining: string;
  unit: string; purchaseDate: string; expiryDate: string | null; status: string; useFirst: boolean; valueAtRisk?: string }[]; manager: boolean; currency?: string }) {
  if (!batches.length) return <p className="inventory-empty">No active batches to show.</p>;
  return <div className="inventory-table-wrap"><table><thead><tr>
    {["Material", "Batch", "Received", "Remaining", "Purchase date", "Expiry date", "Status", ...(manager ? ["Value at risk"] : [])].map((title) => <th key={title}>{title}</th>)}
  </tr></thead><tbody>{batches.map((batch) => <tr key={batch.id}>
    <td>{batch.material}</td><td>{batch.batchNumber}</td><td>{Number(batch.quantityReceived)} {batch.unit}</td><td>{Number(batch.quantityRemaining)} {batch.unit}</td>
    <td>{dateText(batch.purchaseDate)}</td><td>{dateText(batch.expiryDate)}</td><td>{batch.status}{batch.useFirst && batch.status !== "Used up" && <small>Use this batch first</small>}</td>
    {manager && <td>{moneyText(batch.valueAtRisk, currency)}</td>}
  </tr>)}</tbody></table></div>;
}
