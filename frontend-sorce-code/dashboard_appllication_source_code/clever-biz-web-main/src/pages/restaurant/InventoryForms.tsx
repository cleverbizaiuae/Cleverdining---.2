import { useRef, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { Boxes, Plus } from "lucide-react";
import { errorText } from "./tableService";
import {
  dateText, getInventory, inventoryKey, moneyText, quantityText, readPhoto, reasons, units,
  type Category, type ItemLink, type Material, type PrepRecipe, type Purchase, type Supplier,
} from "./inventory";
import {
  areaClass, buttonClass, CategoryTabs, DialogFooter, Field, GeneratePhoto, inputClass, linkClass, Modal, Muted, Notice, Panel, secondaryClass, useInventoryTools,
} from "./InventoryUi";

type Close = { onClose: () => void };
const text = (data: FormData, name: string) => String(data.get(name) ?? "").trim();
const orNull = (data: FormData, name: string) => text(data, name) || null;
const stamp = (data: FormData) => (text(data, "recordedAt") ? { recordedAt: new Date(text(data, "recordedAt")).toISOString() } : {});
const Recorded = () => <Field label="Recorded date and time"><input type="datetime-local" name="recordedAt" className={inputClass} /></Field>;

export function MaterialPhoto({ material, size }: { material: Material; size: string }) {
  return material.image ? <img src={material.image} alt="" loading="lazy" className={`${size} shrink-0 rounded-[6px] object-cover`} />
    : <span className={`grid ${size} shrink-0 place-items-center rounded-[6px] text-slate-500`}><Boxes size={20} /></span>;
}

export function UsageDialog({ materials, categories, material, waste, onClose }: Close & {
  materials: Material[]; categories: Category[]; material?: Material; waste?: boolean;
}) {
  const { manager, busy, problem, save } = useInventoryTools();
  const [category, setCategory] = useState(material?.categoryId ?? "");
  const [materialId, setMaterial] = useState(material?.id ?? "");
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState(waste ? "Wastage" : "");
  const [another, setAnother] = useState(false);
  const chosen = materials.find((entry) => entry.id === materialId);
  const visible = materials.filter((entry) => !category || entry.categoryId === category);
  const step = !materialId ? (category ? 1 : 0) : !Number(amount) ? 2 : 3;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const saved = await save("usage", "post", { materialId, quantity: amount, reason, note: text(data, "note"), ...stamp(data) }, "Stock use saved.");
    if (!saved) return;
    if (!another) return onClose();
    form.reset();
    setAmount("");
    setReason("");
  }

  return <Modal title="Record stock use or waste" size="large" busy={busy} problem={problem} onClose={onClose}>
    <ol className="grid grid-cols-2 gap-2 sm:grid-cols-4" aria-label="Stock use steps">
      {["Category", "Material", "Quantity", "Reason"].map((label, index) => <li key={label} aria-current={step === index ? "step" : undefined}
        className={`flex min-h-12 items-center gap-2 rounded-[6px] border px-3 text-sm ${step === index ? "border-blue-600 bg-blue-50 font-semibold text-blue-900" : "border-slate-200 bg-white text-slate-500"}`}>
        <span className="grid h-6 w-6 shrink-0 place-items-center text-xs font-medium text-slate-700">{index + 1}</span>{label}</li>)}
    </ol>
    <Panel title="1. Choose a category">
      <CategoryTabs label="Stock use categories" value={category} options={[{ id: "", name: "All" }, ...categories]}
        onChange={(id) => { setCategory(id); setMaterial(""); }} />
    </Panel>
    <Panel title="2. Choose a material">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
        {visible.map((entry) => <button key={entry.id} type="button" aria-pressed={materialId === entry.id} onClick={() => setMaterial(entry.id)}
          className={`flex min-h-14 min-w-0 items-center gap-1.5 rounded-[6px] border px-2 py-1.5 text-left sm:gap-2 sm:px-3 ${materialId === entry.id ? "border-blue-600 bg-blue-50 ring-1 ring-blue-100" : "border-slate-200 bg-white hover:bg-slate-50"}`}>
          <MaterialPhoto material={entry} size="h-10 w-10" />
          <span className="min-w-0 flex-1"><span className="block text-sm/5 font-medium text-slate-900 [overflow-wrap:anywhere]">{entry.name}</span>
            <span className="block text-xs tabular-nums text-slate-600">{quantityText(entry.stockQuantity)} {entry.unit} in stock</span></span>
        </button>)}
        {!visible.length && <p className="col-span-full py-3 text-sm text-slate-500">No materials in this category.</p>}
      </div>
    </Panel>
    {chosen && <Panel title="3. Enter quantity and reason"><form onSubmit={submit} className="space-y-6">
      <div className="grid gap-6 lg:grid-cols-2">
        <div className="min-w-0">
          <p className="mb-2 text-sm text-slate-700">Amount used</p>
          <div className="flex min-h-16 overflow-hidden rounded-[6px] border border-slate-300 focus-within:border-blue-500 focus-within:ring-2 focus-within:ring-blue-100">
            <input autoFocus required type="number" inputMode="decimal" min="0.001" step="0.001" value={amount} onChange={(event) => setAmount(event.target.value)}
              aria-label={`Amount used in ${chosen.unit}`} className="min-w-0 flex-1 border-0 bg-white px-4 text-2xl! font-semibold! tabular-nums text-slate-900 outline-none" />
            <span className="flex min-w-16 items-center justify-center px-3 text-sm font-semibold text-slate-600">{chosen.unit}</span>
          </div>
          <p className="mt-2 text-sm text-slate-500">Recorded stock: {quantityText(chosen.stockQuantity)} {chosen.unit}</p>
          <div className="mt-4 flex max-w-sm justify-end"><button type="button" className="min-h-9 rounded-[6px] px-3 text-slate-600 hover:bg-slate-100" onClick={() => setAmount("")}>Clear amount</button></div>
          <div className="grid max-w-sm grid-cols-3 gap-2" role="group" aria-label="Quantity keypad">
            {["1", "2", "3", "4", "5", "6", "7", "8", "9", ".", "0", "⌫"].map((key) => <button key={key} type="button" aria-label={key === "⌫" ? "Delete last digit" : undefined}
              className="h-9 rounded-[6px] border border-slate-300 bg-white text-slate-800 active:bg-slate-100"
              onClick={() => setAmount((current) => key === "⌫" ? current.slice(0, -1) : key !== "." ? current + key : current.includes(".") ? current : (current || "0") + key)}>{key}</button>)}
          </div>
        </div>
        <div className="min-w-0">
          <p className="mb-2 text-sm text-slate-700">4. Choose a reason</p>
          <div className="grid grid-cols-2 gap-2">{reasons.map((entry) => <button key={entry} type="button" aria-pressed={reason === entry} onClick={() => setReason(entry)}
            className={`min-h-9 rounded-[6px] border px-3 text-left ${reason === entry ? "border-blue-600 bg-blue-50 font-medium text-blue-900" : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"}`}>{entry}</button>)}</div>
        </div>
      </div>
      <div className="grid gap-4 border-t border-slate-100 pt-5 sm:grid-cols-2">
        <Field label="Optional note" wide><textarea name="note" maxLength={2000} className={areaClass} /></Field>
        {manager && <Recorded />}
      </div>
      <div className="inventory-dialog-footer flex flex-wrap items-center justify-between gap-3">
        <label className="flex min-h-9 items-center gap-2 text-slate-700"><input type="checkbox" checked={another} onChange={(event) => setAnother(event.target.checked)} />Save and add another</label>
        <button className={`${buttonClass} ml-auto`} disabled={busy || !Number(amount) || !reason}>Save</button>
      </div>
    </form></Panel>}
  </Modal>;
}

export function AddStockDialog({ material, onClose }: Close & { material: Material }) {
  const { manager, busy, problem, save } = useInventoryTools();
  const [amount, setAmount] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    if (await save(`materials/${material.id}/add-stock`, "post", {
      quantity: amount, reason: text(data, "reason"), note: text(data, "note"), expiryDate: orNull(data, "expiryDate"),
      ...(orNull(data, "purchaseDate") ? { purchaseDate: text(data, "purchaseDate") } : {}),
      ...(orNull(data, "unitCost") ? { unitCost: text(data, "unitCost") } : {}),
    }, "Stock added and batch recorded.")) onClose();
  }
  return <Modal title={`Add stock · ${material.name}`} busy={busy} problem={problem} onClose={onClose}>
    <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
      <p className="rounded-[6px] bg-slate-50 p-3 text-sm text-slate-700 sm:col-span-2">Current stock: <strong>{quantityText(material.stockQuantity)} {material.unit}</strong></p>
      <Field label={`Amount added (${material.unit})`}><input required type="number" min="0.001" step="0.001" value={amount} onChange={(event) => setAmount(event.target.value)} className={inputClass} /></Field>
      {manager && <Field label="Unit cost"><input name="unitCost" type="number" min="0" step="0.0001" className={inputClass} /></Field>}
      {manager && <Field label="Purchase date"><input name="purchaseDate" type="date" className={inputClass} /></Field>}
      <Field label="Expiry date"><input name="expiryDate" type="date" className={inputClass} /></Field>
      <Field label="Reason" wide><select name="reason" className={inputClass}><option>Delivery received</option><option>Transfer in</option><option>Found stock</option></select></Field>
      <Field label="Note" wide><input name="note" maxLength={2000} className={inputClass} /></Field>
      <p className="text-sm text-slate-600 sm:col-span-2">New total: <strong>{quantityText(Number(material.stockQuantity) + Number(amount))} {material.unit}</strong></p>
      <DialogFooter busy={busy} onCancel={onClose}><button className={buttonClass} disabled={busy}>Save stock</button></DialogFooter>
    </form>
  </Modal>;
}

export function CountDialog({ material, tracking, onClose }: Close & { material: Material; tracking: boolean }) {
  const { manager, busy, problem, save } = useInventoryTools();
  const [amount, setAmount] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    if (await save(`materials/${material.id}/count`, "post", { countedQuantity: amount, reason: text(data, "reason"), note: text(data, "note"), ...stamp(data) },
      "Stock count saved.")) onClose();
  }
  return <Modal title={`Count stock · ${material.name}`} busy={busy} problem={problem} onClose={onClose}>
    <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
      <p className="rounded-[6px] bg-slate-50 p-3 text-sm text-slate-700 sm:col-span-2">Recorded: <strong>{quantityText(material.stockQuantity)} {material.unit}</strong></p>
      <Field label={`Counted amount (${material.unit})`} wide><input required autoFocus type="number" min="0" step="0.001" value={amount} onChange={(event) => setAmount(event.target.value)} className={inputClass} /></Field>
      {amount !== "" && <p className="text-sm text-slate-600 sm:col-span-2">Difference: <strong>{quantityText(Number(amount) - Number(material.stockQuantity))} {material.unit}</strong></p>}
      <Field label="Reason" wide><input name="reason" required minLength={2} maxLength={100} defaultValue={tracking ? "Stock count" : "Opening count"} className={inputClass} /></Field>
      <Field label="Note" wide><input name="note" maxLength={2000} className={inputClass} /></Field>
      {manager && <Recorded />}
      <DialogFooter busy={busy} onCancel={onClose}><button className={buttonClass} disabled={busy}>Save count</button></DialogFooter>
    </form>
  </Modal>;
}

/** Count many materials in one sitting. A blank line is not counted, which is not the same as zero. */
export function CountSheet({ title, materials, reason, quick = false, onClose }: Close & { title: string; materials: Material[]; reason: string; quick?: boolean }) {
  const { busy, problem, save } = useInventoryTools();
  const due = materials.filter((entry) => entry.countDue).length;
  const [dueOnly, setDueOnly] = useState(quick && due > 0);
  const [amounts, setAmounts] = useState<Record<string, string>>({});
  const listed = dueOnly ? materials.filter((entry) => entry.countDue || amounts[entry.id]) : materials;
  const entered = materials.filter((entry) => (amounts[entry.id] ?? "") !== "");
  async function submit(event: FormEvent) {
    event.preventDefault();
    for (const material of entered) {
      if (!await save(`materials/${material.id}/count`, "post", { countedQuantity: amounts[material.id], reason }, "Stock counts saved.")) return;
      // Clear each saved line, so trying again after a problem cannot repeat it.
      setAmounts((current) => ({ ...current, [material.id]: "" }));
    }
    onClose();
  }
  return <Modal title={title} size="wide" busy={busy} problem={problem} onClose={onClose}>
    <form onSubmit={submit} className="space-y-4">
      <p className="text-sm text-slate-600">Enter what is on the shelf now. Enter 0 if there is none. Lines left blank are not counted.</p>
      {quick && due > 0 && <CategoryTabs label="Materials to count" value={dueOnly ? "due" : "all"} onChange={(id) => setDueOnly(id === "due")}
        options={[{ id: "due", name: `Due now (${due})` }, { id: "all", name: `All materials (${materials.length})` }]} />}
      <div className="divide-y divide-slate-100">{listed.map((material) => <label key={material.id} className="grid grid-cols-[minmax(0,1fr)_minmax(120px,180px)] items-center gap-3 py-2.5 text-sm">
        <span className="min-w-0"><span className="block font-medium text-slate-900 [overflow-wrap:anywhere]">{material.name}</span>
          <span className="text-xs text-slate-500">Recorded {quantityText(material.stockQuantity)} {material.unit}</span></span>
        <span className="flex items-center gap-2"><input type="number" min="0" step="0.001" className={inputClass} aria-label={`Counted ${material.name} in ${material.unit}`}
          value={amounts[material.id] ?? ""} onChange={(event) => setAmounts({ ...amounts, [material.id]: event.target.value })} /><span className="w-11 text-slate-500">{material.unit}</span></span>
      </label>)}</div>
      {!materials.length && <Muted>There is nothing to count.</Muted>}
      <DialogFooter busy={busy} onCancel={onClose}><button className={buttonClass} disabled={busy || !entered.length}>Save {entered.length || ""} {entered.length === 1 ? "count" : "counts"}</button></DialogFooter>
    </form>
  </Modal>;
}

export function MaterialDialog({ material, categories, onClose }: Close & { material?: Material; categories: Category[] }) {
  const { scope, busy, problem, save } = useInventoryTools();
  const [unit, setUnit] = useState<string>(material?.unit ?? "kg");
  const [image, setImage] = useState(material?.image ?? "");
  const [photoProblem, setPhotoProblem] = useState("");
  const nameInput = useRef<HTMLInputElement>(null);
  const suppliers = useQuery({ queryKey: [...inventoryKey(scope), "suppliers"], queryFn: ({ signal }) => getInventory<Supplier[]>(scope, "suppliers", signal), staleTime: 60000 });
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const values = {
      name: text(data, "name"), categoryId: text(data, "categoryId"), unit, image, minimumQuantity: text(data, "minimumQuantity") || "0",
      shelfLifeDays: orNull(data, "shelfLifeDays"), preferredSupplierId: orNull(data, "preferredSupplierId"), station: text(data, "station"),
      yieldPercent: text(data, "yieldPercent") || "100", countFrequency: text(data, "countFrequency"),
      // Blank opening stock means "not counted yet", so it is sent as empty instead of zero.
      ...(!material ? { initialUnitCost: orNull(data, "initialUnitCost"), initialQuantity: orNull(data, "initialQuantity"), initialExpiryDate: orNull(data, "initialExpiryDate") } : {}),
    };
    if (await save(material ? `materials/${material.id}` : "materials", material ? "patch" : "post", values, material ? "Material updated." : "Material added.")) onClose();
  }
  return <Modal title={material ? "Edit material" : "Add material"} size="wide" busy={busy} problem={problem} onClose={onClose}>
    {!categories.length && <Notice tone="warn">Add a category in Settings before adding a material.</Notice>}
    <form onSubmit={submit} className="grid gap-5 p-1 sm:grid-cols-2">
      <Field label="Material name" wide><input ref={nameInput} name="name" required maxLength={120} defaultValue={material?.name} className={inputClass} /></Field>
      <Field label="Category"><select name="categoryId" required defaultValue={material?.categoryId} className={inputClass}>{categories.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}</select></Field>
      <Field label="Unit"><select value={unit} onChange={(event) => setUnit(event.target.value)} className={inputClass}>{units.map((entry) => <option key={entry}>{entry}</option>)}</select></Field>
      <Field label="Minimum stock"><input name="minimumQuantity" type="number" min="0" step="0.001" defaultValue={material ? Number(material.minimumQuantity) : 0} className={inputClass} /></Field>
      <Field label="Shelf life in days"><input name="shelfLifeDays" type="number" min="0" max="3650" defaultValue={material?.shelfLifeDays ?? ""} className={inputClass} /></Field>
      <Field label="Used by"><select name="station" defaultValue={material?.station ?? "kitchen"} className={inputClass}><option value="kitchen">Kitchen</option><option value="bar">Bar</option></select></Field>
      <Field label="Count reminder"><select name="countFrequency" defaultValue={material?.countFrequency ?? "weekly"} className={inputClass}><option value="weekly">Every week</option><option value="daily">Every day</option></select></Field>
      <Field label="Usable part (%)" hint="Lower this if some is lost to trimming or cleaning. At 80%, a recipe that needs 200 g takes 250 g from stock.">
        <input name="yieldPercent" type="number" min="1" max="100" step="0.01" defaultValue={material ? Number(material.yieldPercent) : 100} className={inputClass} /></Field>
      <Field label="Preferred supplier"><select key={suppliers.data ? "ready" : "loading"} name="preferredSupplierId" defaultValue={material?.preferredSupplierId ?? ""} className={inputClass}>
        <option value="">Not set</option>{suppliers.data?.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}</select></Field>
      {!material && <>
        <Field label={`Opening count (${unit})`} hint="Leave blank to count it later."><input name="initialQuantity" type="number" min="0" step="0.001" className={inputClass} /></Field>
        <Field label="Opening unit cost"><input name="initialUnitCost" type="number" min="0" step="0.0001" className={inputClass} /></Field>
        <Field label="Opening stock expiry" wide><input name="initialExpiryDate" type="date" className={inputClass} /></Field>
      </>}
      <Field label="Material photo" wide><input type="file" accept="image/png,image/jpeg,image/webp" className={`${inputClass} py-2`} onChange={(event) => {
        const file = event.target.files?.[0];
        if (!file) return;
        setPhotoProblem("");
        readPhoto(file).then(setImage, (failure) => setPhotoProblem(errorText(failure)));
      }} /></Field>
      <GeneratePhoto scope={scope} kind="material" describe={() => ({ name: nameInput.current?.value ?? "" })} onImage={setImage} onProblem={setPhotoProblem} />
      {photoProblem && <div className="sm:col-span-2"><Notice>{photoProblem}</Notice></div>}
      {image && <div className="sm:col-span-2"><img src={image} alt="Material preview" className="h-20 w-20 rounded-[6px] border border-slate-200 object-cover" />
        <button type="button" className={`mt-2 text-sm ${linkClass}`} onClick={() => setImage("")}>Remove photo</button></div>}
      <DialogFooter busy={busy} onCancel={onClose}><button className={buttonClass} disabled={busy || !categories.length || !suppliers.isFetched}>{material ? "Save changes" : "Add material"}</button></DialogFooter>
    </form>
  </Modal>;
}

const emptyLine = { materialId: "", quantity: "", unitPrice: "", expiryDate: "" };
export function PurchaseDialog({ materials, onClose }: Close & { materials: Material[] }) {
  const { scope, manager, currency, busy, problem, save } = useInventoryTools();
  const [lines, setLines] = useState([{ ...emptyLine, materialId: materials[0]?.id ?? "" }]);
  const [tax, setTax] = useState("0");
  const [discount, setDiscount] = useState("0");
  const suppliers = useQuery({ queryKey: [...inventoryKey(scope), "suppliers"], queryFn: ({ signal }) => getInventory<Supplier[]>(scope, "suppliers", signal), enabled: manager, staleTime: 60000 });
  const update = (index: number, key: keyof typeof emptyLine, value: string) =>
    setLines((current) => current.map((line, position) => position === index ? { ...line, [key]: value } : line));
  const total = lines.reduce((sum, line) => sum + Number(line.quantity) * Number(line.unitPrice), Number(tax) - Number(discount));
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const status = (event.nativeEvent as SubmitEvent).submitter?.getAttribute("value") === "draft" ? "draft" : "received";
    if (await save("purchases", "post", {
      status, note: text(data, "note"), ...(manager ? { supplierId: orNull(data, "supplierId"), taxAmount: tax || "0", discountAmount: discount || "0" } : {}),
      lines: lines.map((line) => ({ materialId: line.materialId, quantity: line.quantity, expiryDate: line.expiryDate || null, ...(manager ? { unitPrice: line.unitPrice || null } : {}) })),
    }, status === "draft" ? "Purchase saved as a draft." : "Delivery received and stock updated.")) onClose();
  }
  return <Modal title="New purchase or delivery" size="wide" busy={busy} problem={problem} onClose={onClose}>
    <form onSubmit={submit} className="space-y-4">
      {manager && <Field label="Supplier"><select name="supplierId" className={inputClass}><option value="">Choose later</option>
        {suppliers.data?.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}</select></Field>}
      <div className="space-y-3">{lines.map((line, index) => <div key={index} className="grid gap-3 rounded-[6px] border border-slate-200 p-3 sm:grid-cols-2">
        <Field label="Material"><select required value={line.materialId} onChange={(event) => update(index, "materialId", event.target.value)} className={inputClass}>
          <option value="">Choose material</option>{materials.map((entry) => <option key={entry.id} value={entry.id}>{entry.name} ({entry.unit})</option>)}</select></Field>
        <Field label="Quantity"><input required type="number" min="0.001" step="0.001" value={line.quantity} onChange={(event) => update(index, "quantity", event.target.value)} className={inputClass} /></Field>
        {manager && <Field label="Unit price"><input type="number" min="0" step="0.0001" value={line.unitPrice} onChange={(event) => update(index, "unitPrice", event.target.value)} className={inputClass} /></Field>}
        <Field label="Expiry date"><input type="date" value={line.expiryDate} onChange={(event) => update(index, "expiryDate", event.target.value)} className={inputClass} /></Field>
        {lines.length > 1 && <button type="button" className={`${secondaryClass} sm:col-span-2`} onClick={() => setLines(lines.filter((_, position) => position !== index))}>Remove line</button>}
      </div>)}</div>
      <button type="button" className={secondaryClass} disabled={lines.length >= 100} onClick={() => setLines([...lines, emptyLine])}><Plus size={15} />Add another material</button>
      {manager && <>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Purchase tax"><input type="number" min="0" step="0.01" value={tax} onChange={(event) => setTax(event.target.value)} className={inputClass} /></Field>
          <Field label="Discount"><input type="number" min="0" step="0.01" value={discount} onChange={(event) => setDiscount(event.target.value)} className={inputClass} /></Field>
        </div>
        <p className="rounded-[6px] bg-slate-50 px-4 py-3 text-sm text-slate-700">Estimated total: <strong>{moneyText(Math.max(0, total), currency)}</strong></p>
      </>}
      <Field label="Note"><textarea name="note" maxLength={2000} className={areaClass} /></Field>
      {!manager && <p className="rounded-[6px] bg-slate-50 p-3 text-sm text-slate-600">Prices are hidden. A manager can add them later.</p>}
      <DialogFooter busy={busy} onCancel={onClose}>
        {manager && <button value="draft" className={secondaryClass} disabled={busy}>Save as draft</button>}
        <button className={buttonClass} disabled={busy}>Add purchase</button>
      </DialogFooter>
    </form>
  </Modal>;
}

/** See a purchase and fill in prices that were not known on delivery. */
export function PurchaseDetailDialog({ purchase, onClose }: Close & { purchase: Purchase }) {
  const { scope, manager, currency, busy, problem, save } = useInventoryTools();
  const detail = useQuery({ queryKey: [...inventoryKey(scope), "purchase", purchase.id], queryFn: ({ signal }) => getInventory<Purchase>(scope, `purchases/${purchase.id}`, signal) });
  const editable = manager && purchase.status === "received";
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    if (await save(`purchases/${purchase.id}/prices`, "put", {
      lines: detail.data?.lines?.map((line) => ({ id: line.id, unitPrice: orNull(data, `price-${line.id}`) })),
      taxAmount: text(data, "tax") || "0", discountAmount: text(data, "discount") || "0",
    }, "Purchase prices saved.")) onClose();
  }
  return <Modal title={purchase.purchaseNumber} busy={busy} problem={problem} onClose={onClose}>
    {detail.isError && <Notice retry={() => void detail.refetch()}>{errorText(detail.error)}</Notice>}
    {detail.isPending && <Muted>Loading purchase…</Muted>}
    {detail.data && <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
      <p className="text-sm text-slate-600 sm:col-span-2">{dateText(purchase.purchaseDate)} · {purchase.supplier || "Supplier not set"}{manager && <> · <strong>{moneyText(detail.data.totalAmount, currency)}</strong></>}</p>
      <div className="divide-y divide-slate-100 sm:col-span-2">{detail.data.lines?.map((line) => <div key={line.id} className="grid grid-cols-[minmax(0,1fr)_minmax(110px,170px)] items-center gap-3 py-2.5 text-sm">
        <span><span className="block font-medium">{line.material}</span><span className="text-xs text-slate-500">{quantityText(line.quantity)} · {line.expiryDate ? `Expires ${dateText(line.expiryDate)}` : "No expiry"}</span></span>
        {editable ? <input name={`price-${line.id}`} type="number" min="0" step="0.0001" defaultValue={line.unitPrice == null ? "" : Number(line.unitPrice)} placeholder="Unit price" aria-label={`Unit price of ${line.material}`} className={inputClass} />
          : manager && <span className="text-right">{moneyText(line.unitPrice, currency)}</span>}
      </div>)}</div>
      {editable && <>
        <Field label="Purchase tax"><input name="tax" type="number" min="0" step="0.01" defaultValue={Number(detail.data.taxAmount)} className={inputClass} /></Field>
        <Field label="Discount"><input name="discount" type="number" min="0" step="0.01" defaultValue={Number(detail.data.discountAmount)} className={inputClass} /></Field>
        <DialogFooter busy={busy} onCancel={onClose}><button className={buttonClass} disabled={busy}>Save prices</button></DialogFooter>
      </>}
    </form>}
  </Modal>;
}

export function SupplierDialog({ supplier, taxLabel, onClose }: Close & { supplier?: Supplier; taxLabel: string }) {
  const { busy, problem, save } = useInventoryTools();
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (await save(supplier ? `suppliers/${supplier.id}` : "suppliers", supplier ? "patch" : "post", Object.fromEntries(new FormData(event.currentTarget)), "Supplier saved.")) onClose();
  }
  return <Modal title={supplier ? "Edit supplier" : "Add supplier"} busy={busy} problem={problem} onClose={onClose}>
    <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
      <Field label="Supplier name" wide><input name="name" required maxLength={160} defaultValue={supplier?.name} className={inputClass} /></Field>
      <Field label="Contact person"><input name="contactPerson" maxLength={160} defaultValue={supplier?.contactPerson} className={inputClass} /></Field>
      <Field label="Phone"><input name="phone" type="tel" maxLength={80} defaultValue={supplier?.phone} className={inputClass} /></Field>
      <Field label="Email"><input name="email" type="email" defaultValue={supplier?.email} className={inputClass} /></Field>
      <Field label={taxLabel}><input name="taxNumber" maxLength={120} defaultValue={supplier?.taxNumber} className={inputClass} /></Field>
      <Field label="Address" wide><textarea name="address" maxLength={1000} defaultValue={supplier?.address} className={areaClass} /></Field>
      <Field label="Notes" wide><textarea name="notes" maxLength={2000} defaultValue={supplier?.notes} className={areaClass} /></Field>
      <DialogFooter busy={busy} onCancel={onClose}><button className={buttonClass} disabled={busy}>Save supplier</button></DialogFooter>
    </form>
  </Modal>;
}

/** Record a dish that was cooked but is not on a paid bill. */
export function DishDialog({ onClose }: Close) {
  const { scope, manager, busy, problem, save } = useInventoryTools();
  const requestId = useRef(crypto.randomUUID());
  const [itemId, setItem] = useState("");
  const [kind, setKind] = useState("staff_meal");
  const items = useQuery({ queryKey: [...inventoryKey(scope), "dish-use"], queryFn: ({ signal }) => getInventory<ItemLink[]>(scope, "dish-use", signal) });
  const chosen = items.data?.find((entry) => String(entry.id) === itemId);
  const kinds = [["staff_meal", "Staff meal"], ["dropped", "Dropped or wrong dish"], ["refire", "Cooked again (refire)"], ...(manager ? [["comp", "Given free to a guest"]] : [])];
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    if (await save("dish-use", "post", {
      requestId: requestId.current, itemId: Number(itemId), quantity: Number(text(data, "quantity")), kind, reason: text(data, "reason"), note: text(data, "note"),
      ...(chosen?.requiresMeasure ? { selectedOptions: { serve: text(data, "serve") } } : {}),
    }, "Dish recorded and stock updated.")) onClose();
  }
  return <Modal title="Record a dish" busy={busy} problem={problem} onClose={onClose}>
    <p className="text-sm text-slate-600">Use this for a dish that was cooked but not paid for. Its full recipe is taken from stock.</p>
    {items.isError && <Notice retry={() => void items.refetch()}>{errorText(items.error)}</Notice>}
    <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
      <Field label="Dish" wide><select required value={itemId} onChange={(event) => setItem(event.target.value)} className={inputClass}>
        <option value="">{items.isPending ? "Loading dishes…" : "Choose dish"}</option>{items.data?.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}</select></Field>
      <Field label="How many"><input name="quantity" type="number" min="1" max="100" required defaultValue={1} className={inputClass} /></Field>
      {chosen?.requiresMeasure && <Field label="Measure"><select name="serve" className={inputClass}><option value="single">Single</option><option value="double">Double</option></select></Field>}
      <Field label="What happened"><select value={kind} onChange={(event) => setKind(event.target.value)} className={inputClass}>{kinds.map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></Field>
      <Field label={kind === "dropped" ? "Reason" : "Reason (optional)"} wide><input name="reason" required={kind === "dropped"} maxLength={100} className={inputClass} /></Field>
      <Field label="Note" wide><input name="note" maxLength={2000} className={inputClass} /></Field>
      <DialogFooter busy={busy} onCancel={onClose}><button className={buttonClass} disabled={busy || !itemId}>Save</button></DialogFooter>
    </form>
  </Modal>;
}

/** Turn raw materials into a prepared one, such as a sauce or dough. */
export function PrepDialog({ onClose }: Close) {
  const { scope, manager, busy, problem, save } = useInventoryTools();
  const [recipeId, setRecipe] = useState("");
  const recipes = useQuery({ queryKey: [...inventoryKey(scope), "prep"], queryFn: ({ signal }) => getInventory<PrepRecipe[]>(scope, "prep", signal) });
  const chosen = recipes.data?.find((entry) => entry.id === recipeId);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    if (await save("prep", "post", { recipeId, quantity: text(data, "quantity"), note: text(data, "note") }, "Batch recorded and stock updated.")) onClose();
  }
  return <Modal title="Make a prep batch" busy={busy} problem={problem} onClose={onClose}>
    <p className="text-sm text-slate-600">This takes the raw materials out of stock and adds the prepared material.</p>
    {recipes.isError && <Notice retry={() => void recipes.refetch()}>{errorText(recipes.error)}</Notice>}
    {recipes.data && !recipes.data.length ? <Muted>There are no prep recipes yet. {manager ? "Add" : "Ask a manager to add"} a recipe in Recipes and choose the material it makes.</Muted> :
      <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
        <Field label="Prep recipe" wide><select required value={recipeId} onChange={(event) => setRecipe(event.target.value)} className={inputClass}>
          <option value="">Choose recipe</option>{recipes.data?.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}</select></Field>
        {chosen && <Field label={`Amount made (${chosen.unit})`} hint={`Makes ${chosen.material}. One recipe batch is ${quantityText(chosen.outputQuantity)} ${chosen.unit}.`} wide>
          <input key={chosen.id} name="quantity" type="number" min="0.001" step="0.001" required defaultValue={Number(chosen.outputQuantity)} className={inputClass} /></Field>}
        <Field label="Note" wide><input name="note" maxLength={2000} className={inputClass} /></Field>
        <DialogFooter busy={busy} onCancel={onClose}><button className={buttonClass} disabled={busy || !chosen}>Save batch</button></DialogFooter>
      </form>}
  </Modal>;
}

export function CategoryDialog({ category, onClose }: Close & { category?: Category }) {
  const { busy, problem, save } = useInventoryTools();
  return <Modal title={category ? "Rename category" : "Add category"} busy={busy} problem={problem} onClose={onClose}>
    <form className="grid gap-4 sm:grid-cols-2" onSubmit={async (event) => {
      event.preventDefault();
      const name = text(new FormData(event.currentTarget), "name");
      if (await save(category ? `categories/${category.id}` : "categories", category ? "patch" : "post", { name }, category ? "Category updated." : "Category added.")) onClose();
    }}>
      <Field label="Category name" wide><input name="name" required autoFocus maxLength={80} defaultValue={category?.name} className={inputClass} /></Field>
      <DialogFooter busy={busy} onCancel={onClose}><button className={buttonClass} disabled={busy}>Save category</button></DialogFooter>
    </form>
  </Modal>;
}
