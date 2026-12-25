import { useRef, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, BookOpen, Plus } from "lucide-react";
import { Link } from "react-router";
import axios from "@/lib/axios";
import { MANAGER_DASHBOARD_PATHS } from "@/lib/auth";
import { errorText } from "./tableService";
import { inventoryKey, inventoryPath, moneyText, units, useInventoryFeature, useInventoryScope, type Portal, type Scope } from "./inventory";
import { InventoryDialog, inventoryField, inventoryPrimary } from "./InventoryForms";
import "./inventory.css";

type Ingredient = { materialId: string | null; name: string; quantity: string; quantityPerPortion: string | null; unit: string };
type Recipe = {
  id: string; name: string; category: string; portionSize: string; image: string; itemId: number | null; itemName: string;
  prepMinutes: number; cookMinutes: number; steps: string[]; chefNote: string; ingredients: Ingredient[];
  costPerPortion?: string; marginPercent?: string;
};
type MaterialOption = { id: string; name: string; unit: string };
type ItemOption = { id: number; name: string; category: string };
const blankIngredient: Ingredient = { materialId: null, name: "", quantity: "", quantityPerPortion: null, unit: "g" };

function useRecipeQuery<T>(scope: Scope, section: string, enabled: boolean) {
  return useQuery({
    queryKey: [...inventoryKey(scope), "recipe-library", section],
    queryFn: async ({ signal }) => (await axios.get<T>(`/api/staff/recipes/${section ? section + "/" : ""}`, {
      signal, params: { portal: scope.portal, restaurantId: scope.restaurantId },
    })).data,
    enabled, staleTime: 30000, retry: false,
  });
}

function RecipeForm({ recipe, items, materials, inventoryEnabled, categories, busy, save }: {
  recipe?: Recipe; items: ItemOption[]; materials: MaterialOption[]; inventoryEnabled: boolean;
  categories: string[]; busy: boolean; save: (values: unknown) => void;
}) {
  const [ingredients, setIngredients] = useState(recipe?.ingredients ?? [blankIngredient]);
  const [steps, setSteps] = useState(recipe?.steps ?? [""]);
  const [photo, setPhoto] = useState(recipe?.image ?? "");
  const [photoError, setPhotoError] = useState("");
  const [reading, setReading] = useState(false);
  const ingredientsChanged = !recipe || ingredients !== recipe.ingredients;
  function update(index: number, data: Partial<Ingredient>) {
    setIngredients((current) => current.map((row, position) => position === index ? { ...row, ...data } : row));
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const input = new FormData(event.currentTarget);
    const data = Object.fromEntries(input.entries());
    const { itemId, ...fields } = data;
    save({ ...fields, prepMinutes: Number(data.prepMinutes || 0), cookMinutes: Number(data.cookMinutes || 0),
      menuItemId: itemId ? Number(itemId) : null, imageData: photo, steps: steps.map((step) => step.trim()).filter(Boolean),
      ...(ingredientsChanged ? { ingredients: ingredients.map(({ quantity, ...row }) => ({
        ...row, ...(quantity ? { quantity } : {}),
      })) } : {}),
    });
  }
  return <form className="inventory-form" onSubmit={submit}>
    <label>Recipe name<input name="name" className={inventoryField} maxLength={120} required defaultValue={recipe?.name} /></label>
    <div className="inventory-fields">
      <label>Category<input name="category" className={inventoryField} list="recipe-categories" maxLength={80} required defaultValue={recipe?.category} />
        <datalist id="recipe-categories">{categories.map((category) => <option key={category} value={category} />)}</datalist></label>
      <label>Portion size<input name="portionSize" className={inventoryField} maxLength={120} required defaultValue={recipe?.portionSize ?? "1 portion"} /></label>
      <label>Prep time in minutes<input name="prepMinutes" className={inventoryField} type="number" min="0" max="1440" defaultValue={recipe?.prepMinutes ?? 0} /></label>
      <label>Cook time in minutes<input name="cookMinutes" className={inventoryField} type="number" min="0" max="1440" defaultValue={recipe?.cookMinutes ?? 0} /></label>
    </div>
    <label>Link to menu item<select aria-label="Link to menu item" name="itemId" className={inventoryField} defaultValue={recipe?.itemId ?? ""}>
      <option value="">No menu item linked</option>{items.map((item) => <option key={item.id} value={item.id}>{item.name} · {item.category}</option>)}
    </select></label>
    <label>Recipe photo<input type="file" className={inventoryField} accept="image/png,image/jpeg,image/webp" onChange={(event) => {
      const file = event.target.files?.[0]; if (!file) return;
      if (file.size > 2 * 1024 * 1024 || !["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
        setPhotoError("Choose a JPEG, PNG, or WebP photo under 2 MB."); return;
      }
      setPhotoError(""); setReading(true);
      const reader = new FileReader();
      reader.onload = () => setPhoto(String(reader.result || ""));
      reader.onerror = () => setPhotoError("The photo could not be read. Choose it again.");
      reader.onloadend = () => setReading(false);
      reader.readAsDataURL(file);
    }} /></label>
    {photoError && <p role="alert" className="inventory-error">{photoError}</p>}
    {photo && <img src={photo} alt="Recipe preview" className="inventory-recipe-photo" />}
    <h3>Ingredients</h3>
    {!inventoryEnabled && <p className="inventory-muted">Enable Inventory to link materials.</p>}
    {ingredients.map((row, index) => <fieldset key={index} className="inventory-fields inventory-purchase-line">
      <legend>Ingredient {index + 1}</legend>
      <label>Ingredient material<select aria-label="Ingredient material" value={row.materialId ?? ""} className={inventoryField} required={!row.name}
        onChange={(event) => {
          const selected = materials.find((item) => item.id === event.target.value);
          update(index, selected ? { materialId: selected.id, name: selected.name, unit: selected.unit, quantity: "" } : { ...blankIngredient });
        }}>
        <option value="">Choose material</option>
        {row.materialId && !materials.some((item) => item.id === row.materialId) && <option value={row.materialId}>{row.name} (unavailable)</option>}
        {materials.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
        {!row.materialId && row.name && <span className="inventory-muted">{row.name}</span>}
      </label>
      {row.materialId || !row.name ? <>
        <label>Amount per portion<input type="number" min=".0001" max="1000000000" step=".0001" required className={inventoryField}
          value={row.quantityPerPortion ?? ""} onChange={(event) => update(index, { quantityPerPortion: event.target.value, quantity: "" })} /></label>
        <label>Unit<select aria-label="Unit" value={row.unit} className={inventoryField} onChange={(event) => update(index, { unit: event.target.value, quantity: "" })}>
          {units.map((unit) => <option key={unit}>{unit}</option>)}</select></label>
      </> : <label>Amount<input value={row.quantity} maxLength={80} required className={inventoryField}
        onChange={(event) => update(index, { quantity: event.target.value })} /></label>}
      {ingredients.length > 1 && <button type="button" className="inventory-button" onClick={() => setIngredients(ingredients.filter((_, position) => position !== index))}>Remove ingredient</button>}
    </fieldset>)}
    <button type="button" className="inventory-button" onClick={() => setIngredients([...ingredients, blankIngredient])} disabled={ingredients.length >= 80}>
      <Plus size={16} /> Add ingredient</button>
    <h3>Method</h3>
    {steps.map((step, index) => <label key={index}>Step {index + 1}<textarea className={inventoryField} rows={2} maxLength={2000} value={step}
      onChange={(event) => setSteps(steps.map((entry, position) => position === index ? event.target.value : entry))} />
      {steps.length > 1 && <button type="button" className="inventory-button" onClick={() => setSteps(steps.filter((_, position) => position !== index))}>Remove step</button>}
    </label>)}
    <button type="button" className="inventory-button" onClick={() => setSteps([...steps, ""])} disabled={steps.length >= 80}><Plus size={16} /> Add step</button>
    <label>Chef note<textarea name="chefNote" maxLength={2000} className={inventoryField} defaultValue={recipe?.chefNote} rows={3} /></label>
    <button className={inventoryPrimary} disabled={busy || !photo || reading || !steps.some((step) => step.trim()) ||
      !ingredients.every((row) => row.materialId ? Number(row.quantityPerPortion) > 0 : Boolean(row.name && row.quantity.trim()))}>{busy ? "Saving…" : "Save recipe"}</button>
  </form>;
}

export default function RecipesWorkspace({ portal, embedded = false }: { portal: Portal; embedded?: boolean }) {
  const { scope, manager } = useInventoryScope(portal);
  const client = useQueryClient();
  const feature = useInventoryFeature(scope, true);
  const enabled = Boolean(feature.data?.entitled && feature.data.recipesEnabled);
  const recipes = useRecipeQuery<Recipe[]>(scope, "", enabled);
  const [view, setView] = useState<{ type: "edit" | "detail" | "delete"; recipe?: Recipe } | null>(null);
  const items = useRecipeQuery<ItemOption[]>(scope, "menu-items", enabled && view?.type === "edit");
  const materials = useRecipeQuery<{ enabled: boolean; materials: MaterialOption[] }>(scope, "materials", enabled && view?.type === "edit");
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const [error, setError] = useState("");
  const [feedback, setFeedback] = useState("");
  const categories = [...new Set(recipes.data?.map((recipe) => recipe.category) ?? [])];
  const visible = recipes.data?.filter((recipe) => (!category || recipe.category === category) &&
    [recipe.name, recipe.category, ...recipe.ingredients.map((row) => row.name)].join(" ").toLowerCase().includes(search.trim().toLowerCase()));

  function open(type: "edit" | "detail" | "delete", recipe?: Recipe) {
    setError(""); setView({ type, recipe });
  }

  async function mutate(method: "post" | "patch" | "delete", values?: unknown) {
    if (lock.current) return;
    lock.current = true; setBusy(true); setError("");
    const id = view?.recipe?.id;
    try {
      await axios.request({
        method, url: `/api/staff/recipes/${id ? id + "/" : ""}`, data: values,
        params: { portal, restaurantId: scope.restaurantId },
      });
      setFeedback(method === "delete" ? "Recipe deleted." : id ? "Recipe updated." : "Recipe saved.");
      setView(null);
      void client.invalidateQueries({ queryKey: inventoryKey(scope) });
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      lock.current = false; setBusy(false);
    }
  }

  const recipe = view?.recipe;
  const inventoryLink = inventoryPath(portal, manager);
  const Surface = embedded ? "section" : "main";
  return <Surface className="inventory-workspace">
    <header className="inventory-header"><div>{embedded ? <h2>Recipes</h2> : <>
      <Link className="inventory-back" to={feature.data?.enabled ? inventoryLink : manager ? MANAGER_DASHBOARD_PATHS[portal] : `/${portal}/chefadmindashboard/orders`}><ArrowLeft size={16} />
        {feature.data?.enabled ? "Inventory" : manager ? "Dashboard" : "Orders"}</Link><h1>Recipes</h1></>}</div>
      {enabled && <button type="button" className={inventoryPrimary} onClick={() => open("edit")}><Plus size={17} /> Add recipe</button>}
    </header>
    {feedback && <p className="inventory-feedback" role="status">{feedback}</p>}
    {feature.isError && <p className="inventory-error" role="alert">{errorText(feature.error)}</p>}
    {feature.data && !enabled && <p className="inventory-panel">Recipes are unavailable for this restaurant.</p>}
    {(feature.isPending || (enabled && recipes.isPending)) && <div className="inventory-material-grid" role="status" aria-label="Loading recipes">
      {[0, 1, 2, 3].map((key) => <div key={key} className="inventory-skeleton" />)}</div>}
    {enabled && recipes.isError && <p className="inventory-error" role="alert">Recipes could not be loaded. <button className="inventory-button" type="button" onClick={() => void recipes.refetch()}>Try again</button></p>}
    {enabled && recipes.data && <section className="inventory-panel">
      <label className="inventory-search">Search recipes<input type="search" className={inventoryField} value={search} onChange={(event) => setSearch(event.target.value)} /></label>
      <div className="inventory-actions" aria-label="Recipe categories">{["", ...categories].map((name) => <button key={name} type="button" className="inventory-button"
        aria-pressed={name === category} onClick={() => setCategory(name)}>{name || "All"}</button>)}</div>
      {!visible?.length && <p className="inventory-empty">{recipes.data.length ? "No recipes match this search." : "No recipes have been added yet."}</p>}
      <div className="inventory-material-grid">{visible?.map((item) => <article className="inventory-material" key={item.id}>
        <button className="inventory-text-link" type="button" onClick={() => open("detail", item)} aria-label={`Open ${item.name}`}>
          {item.image ? <img src={item.image} alt="" className="inventory-recipe-photo" loading="lazy" /> : <BookOpen size={30} />}</button>
        <div><p className="inventory-muted">{item.category}</p><h2><button type="button" className="inventory-text-link" onClick={() => open("detail", item)}>{item.name}</button></h2>
          <p>{item.portionSize}</p><p className="inventory-muted">Prep {item.prepMinutes ? `${item.prepMinutes} min` : "Not set"} · Cook {item.cookMinutes ? `${item.cookMinutes} min` : "Not set"}</p>
          {item.costPerPortion && <p>Cost {moneyText(item.costPerPortion, feature.data?.currency)} · Margin {item.marginPercent}%</p>}</div>
        <button type="button" className="inventory-button" onClick={() => open("edit", item)}>Edit</button>
      </article>)}</div>
    </section>}
    {view && <InventoryDialog title={view.type === "edit" ? recipe ? "Edit recipe" : "Add recipe" : view.type === "delete" ? "Delete recipe?" : recipe?.name ?? "Recipe"}
      close={() => { if (!busy) setView(null); }}>
      {error && <p className="inventory-error" role="alert">{error}</p>}
      {view.type === "edit" && (items.isPending || materials.isPending ? <p role="status">Loading ingredients…</p> :
        <RecipeForm recipe={recipe} items={items.data ?? []} materials={materials.data?.materials ?? []} inventoryEnabled={Boolean(materials.data?.enabled)}
          categories={categories} busy={busy} save={(values) => void mutate(recipe ? "patch" : "post", values)} />)}
      {view.type === "detail" && recipe && <>
        {recipe.image && <img src={recipe.image} alt="" className="inventory-recipe-photo" />}
        <p>{recipe.category} · {recipe.portionSize}</p><p>Menu item: {recipe.itemName || "No menu item linked"}</p>
        <p>Prep {duration(recipe.prepMinutes)} · Cook {duration(recipe.cookMinutes)}</p>
        {recipe.costPerPortion && <p>Cost per portion {moneyText(recipe.costPerPortion, feature.data?.currency)} · Margin {recipe.marginPercent}%</p>}
        <h3>Ingredients</h3><ul className="inventory-simple-list">{recipe.ingredients.map((row, index) => <li key={index}>{row.name}<span>{row.quantity}</span></li>)}</ul>
        <h3>Method</h3><ol className="list-decimal pl-5">{recipe.steps.map((step, index) => <li key={index}>{step}</li>)}</ol>
        {recipe.chefNote && <p><strong>Chef note</strong> {recipe.chefNote}</p>}
        <div className="inventory-actions"><button type="button" className={inventoryPrimary} onClick={() => open("edit", recipe)}>Edit recipe</button>
          <button type="button" className="inventory-button" onClick={() => open("delete", recipe)}>Delete</button></div>
      </>}
      {view.type === "delete" && recipe && <><p>Delete {recipe.name} from the recipe library?</p>
        <div className="inventory-actions"><button type="button" className="inventory-button" onClick={() => open("detail", recipe)}>Cancel</button>
          <button type="button" className={inventoryPrimary} disabled={busy} onClick={() => void mutate("delete")}>Delete recipe</button></div></>}
    </InventoryDialog>}
  </Surface>;
}

function duration(minutes: number) {
  return minutes ? minutes + " min" : "Not set";
}
