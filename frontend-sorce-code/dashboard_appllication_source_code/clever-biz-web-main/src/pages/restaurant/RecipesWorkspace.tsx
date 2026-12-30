import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Clock3, ImagePlus, Pencil, Plus, Search, Trash2, Utensils } from "lucide-react";
import { Link, useSearchParams } from "react-router";
import axios from "@/lib/axios";
import { errorText } from "./tableService";
import { dateText, inventoryKey, inventoryPath, moneyText, quantityText, readPhoto, units, useInventoryFeature, useInventoryScope, type Portal, type Scope } from "./inventory";
import { buttonClass, CategoryTabs, GeneratePhoto, inputClass as stockInputClass, Modal, Notice, outlineClass, ToggleRow, Workspace } from "./InventoryUi";
import { homePath, NotIncluded } from "./InventoryWorkspace";

type Ingredient = { materialId: string | null; name: string; quantity: string; quantityPerPortion: string | null; unit: string };
type RecipeOption = { option: string; value: string; materialId: string; name?: string; quantity: string; unit: string };
type Recipe = {
  id: string; name: string; category: string; portionSize: string; image: string; itemId: number | null; itemName: string;
  prepMinutes: number; cookMinutes: number; steps: string[]; chefNote: string; ingredients: Ingredient[]; options: RecipeOption[];
  active: boolean; changedAt: string; outputMaterialId: string | null; outputQuantity: string | null; outputMaterial: string; outputUnit: string;
  costPerPortion?: string; marginPercent?: string; costPerUnit?: string; costDate?: string | null;
};
type MaterialOption = { id: string; name: string; unit: string; yieldPercent: string };
type ItemOption = { id: number; name: string; category: string; requiresMeasure: boolean; image: string | null };
const inputClass = stockInputClass.replace("h-12", "h-11").replace("rounded-[6px]", "rounded-[10px]").replace("border-slate-300", "border-slate-200");
const primaryClass = buttonClass.replace("bg-[#0055FE]", "bg-[#2463EB]");
const dangerClass = buttonClass.replace("bg-[#0055FE]", "bg-[#EF4444]").replace("hover:bg-[#0047D1]", "hover:bg-[#DC2626]");
const blankIngredient: Ingredient = { materialId: null, name: "", quantity: "", quantityPerPortion: null, unit: "g" };
const isDouble = (row: RecipeOption) => row.option === "serve" && row.value === "double";
const minutes = (value: number) => (value ? `${value} min` : "Not set");

function useRecipeQuery<T>(scope: Scope, section: string, enabled: boolean) {
  return useQuery({
    queryKey: [...inventoryKey(scope), "recipe-library", section],
    queryFn: async ({ signal }) => (await axios.get<T>(`/api/staff/recipes/${section ? section + "/" : ""}`, {
      signal, params: { portal: scope.portal, restaurantId: scope.restaurantId },
    })).data,
    enabled, staleTime: 30000, retry: false,
  });
}

function RecipePhoto({ src, className = "" }: { src?: string | null; className?: string }) {
  const [failed, setFailed] = useState("");
  return src && failed !== src ? <img src={src} alt="" loading="lazy" className={`staff-recipe-photo ${className}`} onError={() => setFailed(src)} />
    : <span className={`staff-recipe-photo ${className}`}><Utensils aria-hidden="true" /></span>;
}

function RecipeForm({ scope, recipe, forItem, items, materials, categories, busy, onCancel, save }: {
  scope: Scope; recipe?: Recipe; /** Start a new recipe for this menu item. */ forItem?: ItemOption; items: ItemOption[]; materials: MaterialOption[]; categories: string[]; busy: boolean; onCancel: () => void; save: (values: unknown) => void;
}) {
  const [ingredients, setIngredients] = useState(recipe?.ingredients.map((row) => ({ ...row, quantityPerPortion: row.quantityPerPortion == null ? null : String(Number(row.quantityPerPortion)) })) ?? [blankIngredient]);
  const [changed, setChanged] = useState(!recipe);
  const [steps, setSteps] = useState(recipe?.steps ?? [""]);
  const [photo, setPhoto] = useState(recipe?.image ?? "");
  const [problem, setProblem] = useState("");
  const [kind, setKind] = useState<"dish" | "prep">(recipe?.outputMaterialId ? "prep" : "dish");
  const [itemId, setItem] = useState(String(recipe?.itemId ?? forItem?.id ?? ""));
  const form = useRef<HTMLFormElement>(null);
  const [outputId, setOutput] = useState(recipe?.outputMaterialId ?? "");
  const [active, setActive] = useState(recipe?.active ?? true);
  const item = items.find((entry) => String(entry.id) === itemId);
  const output = materials.find((entry) => entry.id === outputId);
  const poured = ingredients.find((row) => row.materialId);
  const extra = recipe?.options.find(isDouble);
  const amountLabel = kind === "prep" ? "for the whole batch" : "per portion";

  function update(index: number, values: Partial<Ingredient>) {
    setChanged(true);
    setIngredients((current) => current.map((row, position) => position === index ? { ...row, ...values } : row));
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const read = (name: string) => String(data.get(name) ?? "").trim();
    const method = steps.map((step) => step.trim()).filter(Boolean);
    if (!photo) return setProblem("Upload a recipe photo before saving.");
    if (!method.length) return setProblem("Add at least one method step.");
    if (!ingredients.every((row) => row.materialId ? Number(row.quantityPerPortion) > 0 : row.name && row.quantity.trim())) return setProblem("Choose a material and enter an amount for every ingredient.");
    if (kind === "dish" && itemId && !ingredients.some((row) => row.materialId)) return setProblem("Link at least one ingredient to a material, or stock cannot go down when this dish is sold.");
    setProblem("");
    const double = read("double");
    save({
      name: read("name"), category: read("category"), portionSize: read("portionSize"), chefNote: read("chefNote"),
      prepMinutes: Number(read("prepMinutes") || 0), cookMinutes: Number(read("cookMinutes") || 0), imageData: photo, steps: method, active,
      menuItemId: kind === "dish" && itemId ? Number(itemId) : null, outputMaterialId: kind === "prep" ? outputId : null,
      ...(kind === "prep" ? { outputQuantity: read("outputQuantity") } : {}),
      ...(changed ? { ingredients: ingredients.map((row) => row.materialId ? { materialId: row.materialId, quantityPerPortion: row.quantityPerPortion, unit: row.unit } : { name: row.name, quantity: row.quantity }) } : {}),
      options: [...(recipe?.options.filter((row) => !isDouble(row)) ?? []).map(({ option, value, materialId, quantity, unit }) => ({ option, value, materialId, quantity, unit })),
        ...(item?.requiresMeasure && poured?.materialId && Number(double) ? [{ option: "serve", value: "double", materialId: poured.materialId, quantity: double, unit: poured.unit }] : [])],
    });
  }

  return <form ref={form} onSubmit={submit} className="space-y-5">
    <div className="grid gap-4 sm:grid-cols-2">
      <label className="staff-recipe-label">Recipe name<input name="name" className={inputClass} maxLength={120} required defaultValue={recipe?.name ?? forItem?.name} /></label>
      <label className="staff-recipe-label">Category<input name="category" className={inputClass} list="recipe-categories" maxLength={80} required defaultValue={recipe?.category ?? forItem?.category} />
        <datalist id="recipe-categories">{categories.map((category) => <option key={category} value={category} />)}</datalist></label>
      <label className="staff-recipe-label">Portion size<input name="portionSize" className={inputClass} maxLength={120} required defaultValue={recipe?.portionSize ?? "1 portion"} /></label>
      <label className="staff-recipe-label">What this recipe makes<select className={inputClass} value={kind} onChange={(event) => setKind(event.target.value as "dish" | "prep")}>
        <option value="dish">A dish on the menu</option><option value="prep">A prepared material, such as a sauce</option></select></label>
      {kind === "dish" ? <label className="staff-recipe-label">Link to menu item<select className={inputClass} value={itemId} onChange={(event) => setItem(event.target.value)}>
        <option value="">No menu item linked</option>{items.map((entry) => <option key={entry.id} value={entry.id}>{entry.name} · {entry.category}</option>)}</select></label> : <>
        <label className="staff-recipe-label">Prepared material<select required className={inputClass} value={outputId} onChange={(event) => setOutput(event.target.value)}>
          <option value="">Choose material</option>{materials.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}</select></label>
        <label className="staff-recipe-label">Amount one batch makes{output && ` (${output.unit})`}<input name="outputQuantity" type="number" required min="0.001" step="0.001" className={inputClass} defaultValue={recipe?.outputQuantity ? Number(recipe.outputQuantity) : ""} /></label></>}
      <label className="staff-recipe-label">Prep time in minutes<input name="prepMinutes" className={inputClass} type="number" min="0" max="1440" defaultValue={recipe?.prepMinutes ?? 0} /></label>
      <label className="staff-recipe-label">Cook time in minutes<input name="cookMinutes" className={inputClass} type="number" min="0" max="1440" defaultValue={recipe?.cookMinutes ?? 0} /></label>
    </div>
    <div className="staff-recipe-photo-field">
      <label className="staff-recipe-label">Recipe photo
        <span className="staff-recipe-upload"><ImagePlus size={18} />{photo ? "Change photo" : "Upload photo"}<input type="file" className="sr-only" accept="image/png,image/jpeg,image/webp" onChange={(event) => {
          const file = event.target.files?.[0];
          event.target.value = "";
          if (!file) return;
          setProblem("");
          readPhoto(file).then(setPhoto, (failure) => setProblem(errorText(failure)));
        }} /></span>
        <span className="text-xs font-normal text-slate-500">JPEG, PNG or WebP, up to 2 MB.</span>
      </label>
      <GeneratePhoto scope={scope} kind="recipe" onImage={setPhoto} onProblem={setProblem} describe={() => {
        const data = new FormData(form.current ?? undefined);
        const used = ingredients.map((row) => row.name).filter(Boolean).join(", ");
        return { name: String(data.get("name") ?? ""), detail: [data.get("category") && `Category: ${String(data.get("category"))}.`, used && `Made with ${used}.`].filter(Boolean).join(" ") };
      }} />
      {photo && <img src={photo} alt="Recipe preview" className="staff-recipe-photo-preview" />}
    </div>
    <section className="space-y-3">
      <div className="staff-recipe-section-heading"><div><h3>Ingredients</h3><p>Choose an inventory material and enter its amount {amountLabel}.</p></div>
        <button type="button" className={outlineClass} disabled={ingredients.length >= 80} onClick={() => { setChanged(true); setIngredients([...ingredients, blankIngredient]); }}><Plus size={15} />Add ingredient</button></div>
      {!materials.length && <Notice tone="warn">Add materials in Inventory first, then link them here.</Notice>}
      {ingredients.map((row, index) => <div key={index}><div className="staff-recipe-repeat-row">
        <span className="staff-recipe-row-index">{index + 1}</span>
        <select className={inputClass} aria-label={`Ingredient ${index + 1} material`} value={row.materialId ?? ""} onChange={(event) => {
          const material = materials.find((entry) => entry.id === event.target.value);
          update(index, { materialId: material?.id ?? null, name: material?.name ?? "", unit: material?.unit ?? "g", quantity: "" });
        }}><option value="">{row.materialId === null && row.name ? `${row.name} (not linked)` : "Choose material"}</option>
          {row.materialId && !materials.some((entry) => entry.id === row.materialId) && <option value={row.materialId}>{row.name} (archived)</option>}
          {materials.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}</select>
        {row.materialId || !row.name ? <>
          <input className={inputClass} aria-label={`Ingredient ${index + 1} amount ${amountLabel}`} placeholder="Amount" type="number" min="0.001" step="0.001" value={row.quantityPerPortion ?? ""} onChange={(event) => update(index, { quantityPerPortion: event.target.value, quantity: "" })} />
          <select className={inputClass} aria-label={`Ingredient ${index + 1} unit`} value={row.unit} onChange={(event) => update(index, { unit: event.target.value, quantity: "" })}>{units.map((unit) => <option key={unit}>{unit}</option>)}</select>
        </> : <input className={`${inputClass} col-span-2`} aria-label={`Ingredient ${index + 1} amount`} maxLength={80} value={row.quantity} onChange={(event) => update(index, { quantity: event.target.value })} />}
        {ingredients.length > 1 && <button type="button" aria-label={`Remove ingredient ${index + 1}`} className="staff-recipe-remove-line" onClick={() => { setChanged(true); setIngredients(ingredients.filter((_, position) => position !== index)); }}><Trash2 size={16} /></button>}
      </div>{!row.materialId && row.name && <p className="mt-1 pl-9 text-xs text-amber-800">Not linked to a material, so it is not taken from stock.</p>}</div>)}
      {kind === "dish" && item?.requiresMeasure && <label className="staff-recipe-label max-w-sm">Extra for a double{poured && ` (${poured.unit} of ${poured.name})`}
        <input key={poured?.materialId ?? ""} name="double" type="number" min="0" step="0.001" className={inputClass} disabled={!poured} defaultValue={extra && extra.materialId === poured?.materialId ? Number(extra.quantity) : poured?.quantityPerPortion ?? ""} />
        <span className="text-xs font-normal text-slate-500">Added on top of the single measure when a guest orders a double.</span></label>}
    </section>
    <section className="space-y-3">
      <div className="staff-recipe-section-heading"><div><h3>Method</h3><p>List the preparation steps in order.</p></div>
        <button type="button" className={outlineClass} disabled={steps.length >= 80} onClick={() => setSteps([...steps, ""])}><Plus size={15} />Add step</button></div>
      {steps.map((step, index) => <div className="staff-recipe-step-row" key={index}><span className="staff-recipe-row-index">{index + 1}</span>
        <textarea className={`${inputClass} h-auto min-h-24 py-2`} maxLength={2000} aria-label={`Method step ${index + 1}`} value={step} onChange={(event) => setSteps(steps.map((entry, position) => position === index ? event.target.value : entry))} />
        {steps.length > 1 && <button type="button" aria-label={`Remove step ${index + 1}`} className="staff-recipe-remove-line" onClick={() => setSteps(steps.filter((_, position) => position !== index))}><Trash2 size={16} /></button>}</div>)}
    </section>
    <label className="staff-recipe-label">Chef note (optional)<textarea name="chefNote" className={`${inputClass} h-auto min-h-24 py-2`} maxLength={2000} defaultValue={recipe?.chefNote} /></label>
    <ToggleRow label="Recipe in use" hint="Turn off to keep the recipe without using it for stock." checked={active} onChange={setActive} />
    {recipe && <p className="text-sm text-slate-500">Changes apply to new orders. Orders already sent keep the recipe they were sent with.</p>}
    {problem && <Notice>{problem}</Notice>}
    <div className="inventory-dialog-footer flex flex-wrap justify-end gap-2"><button className={primaryClass} disabled={busy}>{busy ? "Saving…" : "Save recipe"}</button>
      <button type="button" className={outlineClass} disabled={busy} onClick={onCancel}>Cancel</button></div>
  </form>;
}

type View = { type: "edit" | "detail" | "delete"; recipe?: Recipe; forItem?: ItemOption };
export default function RecipesWorkspace({ portal, embedded = false }: { portal: Portal; embedded?: boolean }) {
  const { scope, manager, role } = useInventoryScope(portal);
  const client = useQueryClient();
  const feature = useInventoryFeature(scope, true);
  const enabled = Boolean(feature.data?.enabled);
  const recipes = useRecipeQuery<Recipe[]>(scope, "", enabled);
  const [view, setView] = useState<View | null>(null);
  const items = useRecipeQuery<ItemOption[]>(scope, "menu-items", enabled);
  const materials = useRecipeQuery<{ materials: MaterialOption[] }>(scope, "materials", enabled && manager && view?.type === "edit");
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [busy, setBusy] = useState(false);
  const [params, setParams] = useSearchParams();
  const wanted = Number(params.get("itemId")) || null;
  const lock = useRef(false);
  const [problem, setProblem] = useState("");
  const [notice, setNotice] = useState("");
  const rows = useMemo(() => recipes.data ?? [], [recipes.data]);
  const categories = useMemo(() => [...new Set(rows.map((row) => row.category))].sort((a, b) => a.localeCompare(b)), [rows]);
  const visible = rows.filter((row) => (!category || row.category === category) &&
    [row.name, row.category, ...row.ingredients.map((line) => line.name)].join(" ").toLowerCase().includes(search.trim().toLowerCase()));
  const currency = feature.data?.currency;
  const recipe = view?.recipe;
  const photoOf = (row: Recipe) => row.image || items.data?.find((item) => item.id === row.itemId)?.image;
  const costText = (row: Recipe) => row.costPerPortion ? `Cost ${moneyText(row.costPerPortion, currency)}${row.marginPercent ? ` · Margin ${row.marginPercent}%` : ""}`
    : row.costPerUnit ? `Cost ${quantityText(row.costPerUnit)} ${currency ?? ""} per ${row.outputUnit}` : "";

  // An alert or the menu list can link straight to the recipe of one menu item.
  useEffect(() => {
    if (!wanted || !recipes.data || !items.data) return;
    const existing = recipes.data.find((row) => row.itemId === wanted);
    const forItem = items.data.find((item) => item.id === wanted);
    if (existing) setView({ type: manager ? "edit" : "detail", recipe: existing });
    else if (manager && forItem) setView({ type: "edit", forItem });
    setParams({}, { replace: true });
  }, [wanted, recipes.data, items.data, manager, setParams]);

  function open(next: View) { setProblem(""); setNotice(""); setView(next); }
  async function mutate(method: "post" | "patch" | "delete", values?: unknown) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setProblem("");
    try {
      await axios.request({ method, url: `/api/staff/recipes/${recipe ? recipe.id + "/" : ""}`, data: values, params: { portal, restaurantId: scope.restaurantId } });
      setNotice(method === "delete" ? "Recipe deleted." : recipe ? "Recipe updated." : "Recipe saved.");
      setView(null);
      void client.invalidateQueries({ queryKey: inventoryKey(scope) });
    } catch (failure) {
      setProblem(errorText(failure));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  if (feature.data && !enabled) return embedded ? <p role="status">Recipes are not included in your plan.</p> : <NotIncluded back={homePath(portal, manager, role)} />;
  const Heading = embedded || manager ? "h2" : "h1";
  const loading = feature.isPending || (enabled && recipes.isPending);
  return <Workspace framed={embedded || manager} className={embedded ? "staff-recipes staff-recipes--embedded" : "staff-recipes"}>
    {!embedded && !manager && enabled && <Link className="mb-3 inline-flex items-center gap-1.5 text-sm font-medium text-[#0055FE] hover:underline" to={inventoryPath(portal, role)}><ArrowLeft size={16} />Inventory</Link>}
    <header className="staff-recipes-toolbar"><div><Heading>Recipes</Heading><p>{rows.length} {rows.length === 1 ? "recipe" : "recipes"}</p></div>
      {enabled && manager && <button type="button" className={primaryClass} onClick={() => open({ type: "edit" })}><Plus size={16} />Add recipe</button>}</header>
    {notice && <div className="mb-4"><Notice tone="good">{notice}</Notice></div>}
    {feature.isError && <Notice retry={() => void feature.refetch()}>{errorText(feature.error)}</Notice>}
    {enabled && <div className="staff-recipes-filters">
      <label className="staff-recipes-search"><Search size={16} /><span className="sr-only">Search recipes</span><input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search recipes" /></label>
      <CategoryTabs label="Filter recipes by category" value={category} onChange={setCategory} options={[{ id: "", name: "All categories" }, ...categories.map((name) => ({ id: name, name }))]} />
    </div>}
    {loading && <div className="staff-recipes-grid" role="status" aria-label="Loading recipes">{[0, 1, 2, 3].map((key) => <div key={key} className="staff-recipe-skeleton" />)}</div>}
    {enabled && recipes.isError && <div className="staff-recipes-empty" role="alert"><p>Recipes could not be loaded.</p><button type="button" className={outlineClass} onClick={() => void recipes.refetch()}>Try again</button></div>}
    {recipes.data && (visible.length ? <div className="staff-recipes-grid">{visible.map((row) => <article className="staff-recipe-card" key={row.id}>
      <button type="button" className="staff-recipe-open" onClick={() => open({ type: "detail", recipe: row })}><RecipePhoto src={photoOf(row)} />
        <span className="staff-recipe-card-copy"><span className="staff-recipe-category">{row.category}{!row.active && " · Not in use"}</span><strong>{row.name}</strong>
          <span className="staff-recipe-meta"><span><Clock3 size={14} />Prep {minutes(row.prepMinutes)}</span><span><Clock3 size={14} />Cook {minutes(row.cookMinutes)}</span></span>
          {costText(row) && <span className="text-xs/[18px] font-medium text-slate-600">{costText(row)}</span>}
          <span className="text-xs text-slate-500">{row.outputMaterial ? `Makes ${row.outputMaterial}` : row.itemName ? `Changed on ${dateText(row.changedAt)}` : "Not linked to a menu item"}</span></span></button>
      <div className="staff-recipe-card-actions"><span>{row.portionSize}</span>{manager && <button type="button" aria-label={`Edit ${row.name}`} onClick={() => open({ type: "edit", recipe: row })}><Pencil size={15} />Edit</button>}</div>
    </article>)}</div> : <div className="staff-recipes-empty"><p>{rows.length ? "No recipes match this search." : "No recipes have been added yet."}</p>
      {manager && !rows.length && <button type="button" className={outlineClass} onClick={() => open({ type: "edit" })}>Add recipe</button>}</div>)}

    {view?.type === "edit" && <Modal title={recipe ? "Edit recipe" : "Add recipe"} description="Save the recipe for this restaurant’s chefs and managers." size="wide" look="form" busy={busy} problem={problem} onClose={() => setView(null)}>
      {items.isError || materials.isError ? <Notice retry={() => { void items.refetch(); void materials.refetch(); }}>The menu items and materials could not be loaded.</Notice> :
        !items.data || !materials.data ? <p role="status">Loading ingredients…</p> :
          <RecipeForm scope={scope} recipe={recipe} forItem={view.forItem} items={items.data} materials={materials.data.materials} categories={categories} busy={busy} onCancel={() => setView(null)} save={(values) => void mutate(recipe ? "patch" : "post", values)} />}
    </Modal>}
    {view?.type === "detail" && recipe && <Modal title={recipe.name} size="detail" look="photo" onClose={() => setView(null)}>
      <RecipePhoto src={photoOf(recipe)} className="staff-recipe-detail-photo" />
      <div className="space-y-5 px-6 pt-2">
      <div className="flex flex-wrap items-start justify-between gap-3"><div><span className="staff-recipe-category">{recipe.category}</span><h2 className="text-base font-semibold text-slate-900">{recipe.name}</h2>
        <p className="mt-1 text-sm text-slate-500">{recipe.portionSize}{recipe.itemName && ` · Linked to ${recipe.itemName}`}{recipe.outputMaterial && ` · Makes ${quantityText(recipe.outputQuantity ?? 0)} ${recipe.outputUnit} of ${recipe.outputMaterial}`}</p>
        <p className="mt-1 text-sm text-slate-500">Changed on {dateText(recipe.changedAt)}{!recipe.active && " · Not in use"}</p></div>
        {manager && <div className="flex gap-2"><button type="button" className={outlineClass} onClick={() => open({ type: "edit", recipe })}><Pencil size={15} />Edit</button>
          <button type="button" className={outlineClass} onClick={() => open({ type: "delete", recipe })}><Trash2 size={15} />Delete</button></div>}</div>
      <div className="staff-recipe-time-summary"><span><strong>Prep</strong>{minutes(recipe.prepMinutes)}</span><span><strong>Cook</strong>{minutes(recipe.cookMinutes)}</span></div>
      {costText(recipe) && <dl className="grid grid-cols-2 gap-3 rounded-[6px] border border-slate-200 p-4 text-sm [&_dd]:text-right [&_dd]:font-semibold [&_dt]:text-slate-600">
        {recipe.costPerPortion ? <><dt>Cost per portion</dt><dd>{moneyText(recipe.costPerPortion, currency)}</dd>{recipe.marginPercent && <><dt>Menu margin</dt><dd>{recipe.marginPercent}%</dd></>}</>
          : <><dt>Cost per {recipe.outputUnit}</dt><dd>{quantityText(recipe.costPerUnit ?? 0)} {currency}</dd></>}
        {recipe.costDate && <><dt>Based on prices from</dt><dd>{dateText(recipe.costDate)}</dd></>}</dl>}
      <div className="grid gap-6 md:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
        <section><h3 className="staff-recipe-detail-heading">Ingredients</h3><ul className="staff-recipe-ingredients">{recipe.ingredients.map((row, index) => <li key={index}><strong>{row.quantity}</strong><span>{row.name}</span></li>)}
          {recipe.options.map((row) => <li key={row.option + row.value + row.materialId}><strong>+{quantityText(row.quantity)} {row.unit}</strong><span>{row.name} for a {row.value}</span></li>)}</ul></section>
        <section><h3 className="staff-recipe-detail-heading">Method</h3><ol className="staff-recipe-method">{recipe.steps.map((step, index) => <li key={index}><span className="staff-recipe-row-index">{index + 1}</span><p>{step}</p></li>)}</ol></section>
      </div>
      {recipe.chefNote && <section><h3 className="staff-recipe-detail-heading">Chef note</h3><p className="whitespace-pre-wrap text-sm leading-6 text-slate-700">{recipe.chefNote}</p></section>}
      </div>
    </Modal>}
    {view?.type === "delete" && recipe && <Modal title="Delete recipe?" size="confirm" look="confirm" busy={busy} problem={problem} onClose={() => setView(null)}>
      <p className="text-sm text-slate-500">This removes “{recipe.name}”.{recipe.itemName && ` Stock will no longer go down when ${recipe.itemName} is sold.`} Past stock history is kept.</p>
      <div className="flex justify-end gap-2"><button type="button" className={outlineClass} disabled={busy} onClick={() => setView(null)}>Cancel</button>
        <button type="button" className={dangerClass} disabled={busy} onClick={() => void mutate("delete")}>{busy ? "Deleting…" : "Delete recipe"}</button></div>
    </Modal>}
  </Workspace>;
}
