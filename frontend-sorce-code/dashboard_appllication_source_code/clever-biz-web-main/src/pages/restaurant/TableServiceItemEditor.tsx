import { useEffect, useState, type FormEvent } from "react";
import { Dialog, DialogPanel, DialogTitle } from "@headlessui/react";
import { ImagePlus, X } from "lucide-react";
import { isAxiosError } from "axios";
import axiosInstance from "@/lib/axios";
import { invalidateApiCache } from "@/lib/requestCache";
import type { Category, MenuSection, SubCategory } from "@/context/ownerContext";
import type { FoodItem } from "@/types";

const imageTypes = ["image/jpeg", "image/png", "image/webp"];
const field = "block space-y-1.5 text-xs font-medium text-slate-700";
const input = "w-full min-w-0 rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-900 focus:border-[#0055FE] focus:outline-none disabled:bg-slate-50";

async function prepareImage(file: Blob, longestEdge: number) {
  if (!imageTypes.includes(file.type)) throw new Error("Choose a JPEG, PNG or WebP image.");
  if (file.size > 15 * 1024 * 1024) throw new Error("Choose an image under 15 MB.");

  const bitmap = await createImageBitmap(file);
  try {
    const scale = Math.min(1, longestEdge / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    const context = canvas.getContext("2d");
    if (!context) throw new Error("Image processing is unavailable in this browser.");
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const data = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/webp", 0.84));
    if (!data || data.type !== "image/webp") throw new Error("The image could not be converted to WebP.");
    if (4 * Math.ceil(data.size / 3) + "data:image/webp;base64,".length > 740_000) {
      throw new Error("The prepared image is too large. Choose a smaller image.");
    }
    return new File([data], "menu-item.webp", { type: "image/webp" });
  } finally {
    bitmap.close();
  }
}

function errorMessage(error: unknown, fallback: string) {
  if (isAxiosError<Record<string, unknown>>(error) && error.response) {
    const detail = error.response.data;
    const first = detail?.detail ?? detail?.error ?? (detail && Object.values(detail)[0]);
    const message = Array.isArray(first) ? first[0] : first;
    return typeof message === "string" ? message : fallback;
  }
  return error instanceof Error ? error.message : fallback;
}

type Props = {
  item: FoodItem | null;
  initialSection: MenuSection;
  hasBar: boolean;
  restaurantId: string | null;
  currency: string;
  categories: Category[];
  subCategories: SubCategory[];
  onClose: () => void;
  onSaved: () => void;
};

export default function TableServiceItemEditor({ item, initialSection, hasBar, restaurantId, currency, categories, subCategories, onClose, onSaved }: Props) {
  const [draft, setDraft] = useState({
    name: item?.item_name ?? "",
    price: item ? String(item.price) : "",
    discount: String(item?.discount_percentage ?? 0),
    description: item?.description ?? "",
    category: String(item?.category_id ?? ""),
    subCategory: String(item?.sub_category_id ?? ""),
    station: item?.station_id ?? (initialSection === "bar" ? "bar" : "kitchen"),
    alcoholic: item?.is_alcoholic ?? false,
    doublePrice: String(item?.double_upgrade_price ?? 0),
    available: item?.availability ?? true,
  });
  const [image, setImage] = useState<File | null>();
  const [imagePreview, setImagePreview] = useState<string>();
  const [processingImage, setProcessingImage] = useState(false);
  const [imageError, setImageError] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");

  const destination = hasBar ? draft.station : "kitchen";
  const isBar = destination === "bar";
  const alcoholic = isBar && draft.alcoholic;
  const preferredSection = isBar ? "bar" : "menu";
  const matchingCategories = categories.filter((category) => !category.parent_category && (hasBar || category.menu_section !== "bar"))
    .sort((left, right) => Number((right.menu_section ?? "menu") === preferredSection) - Number((left.menu_section ?? "menu") === preferredSection));
  const matchingSubCategories = subCategories.filter((category) => String(category.parent_category) === draft.category);
  const shownImage = image === undefined ? item?.image1 : imagePreview;
  const busy = saving || processingImage;

  useEffect(() => {
    if (!image) return;
    const url = URL.createObjectURL(image);
    setImagePreview(url);
    return () => URL.revokeObjectURL(url);
  }, [image]);

  function changeDestination(station: "kitchen" | "bar") {
    setDraft({
      ...draft,
      station,
      alcoholic: station === "bar" && draft.alcoholic,
      doublePrice: station === "bar" ? draft.doublePrice : "0",
    });
  }

  async function updateImage(getFile: () => Promise<Blob>, size: number) {
    setImageError("");
    setProcessingImage(true);
    try {
      setImage(await prepareImage(await getFile(), size));
    } catch (error) {
      setImageError(errorMessage(error, "The image could not be prepared."));
    } finally {
      setProcessingImage(false);
    }
  }

  async function generateImage() {
    await updateImage(async () => {
      const { data } = await axiosInstance.post<{ image: string }>("/owners/generate-image/", {
        prompt: [draft.name.trim(), draft.description.trim()].filter(Boolean).join(" — "),
      });
      if (!/^data:image\/(jpeg|png|webp);base64,/.test(data.image)) throw new Error("The image provider returned an unsupported image.");
      return (await fetch(data.image)).blob();
    }, 1200);
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!draft.name.trim()) {
      setSaveError("Enter an item name.");
      return;
    }
    setSaving(true);
    setSaveError("");
    const body = new FormData();
    if (draft.name.trim() !== item?.item_name) body.set("item_name", draft.name.trim());
    body.set("category", draft.category);
    body.set("sub_category", draft.subCategory);
    body.set("price", draft.price);
    body.set("discount_percentage", draft.discount || "0");
    body.set("description", draft.description);
    body.set("availability", String(draft.available));
    if (hasBar) {
      body.set("station_id", destination);
      body.set("is_alcoholic", String(alcoholic));
      body.set("double_upgrade_price", alcoholic ? draft.doublePrice : "0");
    }
    if (image !== undefined) body.set("image1", image ?? "");
    const config = {
      params: { catalog_mode: "table-service", restaurant_id: restaurantId },
      headers: { "Content-Type": "multipart/form-data" },
    };
    try {
      if (item) await axiosInstance.patch(`/owners/items/${item.id}/`, body, config);
      else await axiosInstance.post("/owners/items/", body, config);
      invalidateApiCache("items");
      onSaved();
    } catch (error) {
      setSaveError(errorMessage(error, "The item could not be saved. Try again."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog open onClose={() => !busy && onClose()} className="fixed inset-0 z-[60]">
      <div className="fixed inset-0 bg-black/50 backdrop-blur-sm" aria-hidden="true" />
      <div className="fixed inset-0 grid place-items-center p-4">
        <DialogPanel className="flex max-h-[90dvh] w-full max-w-lg flex-col overflow-hidden rounded-2xl bg-white shadow-2xl">
          <header className="flex shrink-0 items-center justify-between border-b border-slate-100 px-6 py-4">
            <DialogTitle className="text-lg font-semibold text-slate-900">{item ? "Edit item" : "Add item"}</DialogTitle>
            <button type="button" aria-label="Close" onClick={onClose} disabled={busy} className="p-1.5 text-slate-500 hover:bg-slate-100"><X size={18} /></button>
          </header>
          <form onSubmit={save} className="flex min-h-0 flex-col">
            <div className="min-h-0 overflow-y-auto">
            <fieldset disabled={busy} className="space-y-4 px-6 py-4">
              <label className={field}>Item name
                <input data-autofocus className={input} required maxLength={160} value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
              </label>
              {hasBar && (
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className={field}>
                    <label htmlFor="table-item-destination">Destination</label>
                    <select id="table-item-destination" className={input} value={destination} onChange={(e) => changeDestination(e.target.value === "bar" ? "bar" : "kitchen")}>
                      <option value="kitchen">Kitchen</option><option value="bar">Bar</option>
                    </select>
                  </div>
                  {isBar && <label className="flex items-center gap-2 text-sm font-medium text-slate-700"><input type="checkbox" role="switch" checked={draft.alcoholic} onChange={(e) => setDraft({ ...draft, alcoholic: e.target.checked })} />Alcoholic</label>}
                </div>
              )}
              <div className="grid gap-4 sm:grid-cols-2">
                <div className={field}>
                  <label htmlFor="table-item-category">Category</label>
                  <select id="table-item-category" className={input} required value={draft.category} onChange={(e) => setDraft({ ...draft, category: e.target.value, subCategory: "" })}>
                    <option value="">Select category</option>
                    {matchingCategories.map((category) => <option key={category.id} value={category.id}>{category.Category_name}</option>)}
                  </select>
                </div>
                <div className={field}>
                  <label htmlFor="table-item-sub-category">Sub-category</label>
                  <select id="table-item-sub-category" className={input} disabled={!draft.category} value={draft.subCategory} onChange={(e) => setDraft({ ...draft, subCategory: e.target.value })}>
                    <option value="">Select sub-category</option>
                    {matchingSubCategories.map((category) => <option key={category.id} value={category.id}>{category.Category_name}</option>)}
                  </select>
                </div>
                <label className={field}>Price ({currency})
                  <input className={input} type="number" required min="0" step="0.01" value={draft.price} onChange={(e) => setDraft({ ...draft, price: e.target.value })} />
                </label>
                <label className={field}>Discount (%)
                  <input className={input} type="number" min="0" max="100" step="0.01" value={draft.discount} onChange={(e) => setDraft({ ...draft, discount: e.target.value })} />
                </label>
              </div>
              {alcoholic && <label className={field}>Double upgrade ({currency})
                <input className={input} type="number" required min="0" max="100000" step="0.01" value={draft.doublePrice} onChange={(e) => setDraft({ ...draft, doublePrice: e.target.value })} />
              </label>}
              <label className={field}>Description
                <textarea className={`${input} min-h-20`} value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
              </label>
              <div className="space-y-2">
                <p className="text-xs font-medium text-slate-700">Item image</p>
                <div className="flex flex-wrap items-center gap-2">
                  <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-2 text-xs font-medium text-slate-700 focus-within:ring-2 focus-within:ring-[#0055FE]">
                    <ImagePlus size={15} /> Upload image
                    <input type="file" className="sr-only" accept={imageTypes.join(",")} onChange={(e) => {
                      const file = e.target.files?.[0];
                      e.target.value = "";
                      if (file) void updateImage(async () => file, 1600);
                    }} />
                  </label>
                  <button type="button" onClick={() => void generateImage()} disabled={!draft.name.trim() || !draft.category} className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-medium text-[#0055FE] disabled:opacity-40">Generate with AI</button>
                </div>
                {processingImage && <p role="status" className="text-xs text-slate-500">Preparing image…</p>}
                {imageError && <p role="alert" className="text-xs text-red-700">{imageError}</p>}
                {shownImage && image !== null && <div className="relative w-fit rounded-lg border border-slate-200">
                  <img src={shownImage} alt="Item preview" className="max-h-40 rounded-lg object-contain" />
                  <button type="button" aria-label="Remove image" className="absolute top-1 right-1 rounded-md bg-white p-1 text-slate-700" onClick={() => { setImage(null); setImagePreview(undefined); }}><X size={16} /></button>
                </div>}
              </div>
              <label className={field}>Video
                <input className={input} placeholder="Video is unavailable for Table Service" disabled />
              </label>
              <label className="flex items-center justify-between gap-2 text-sm font-medium text-slate-700">
                Availability
                <span className="flex items-center gap-2"><input type="checkbox" role="switch" checked={draft.available} onChange={(e) => setDraft({ ...draft, available: e.target.checked })} /><span aria-hidden="true">{draft.available ? "On" : "Off"}</span></span>
              </label>
              {saveError && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{saveError}</p>}
            </fieldset>
            </div>
            <footer className="flex shrink-0 justify-end gap-3 border-t border-slate-100 px-6 py-4">
              <button type="button" disabled={busy} onClick={onClose} className="rounded-lg border border-slate-200 px-4 py-2 text-sm text-slate-700">Cancel</button>
              <button type="submit" disabled={busy} className="rounded-lg bg-[#0055FE] px-4 py-2 text-sm font-semibold text-white disabled:opacity-60">{saving ? "Saving…" : "Save item"}</button>
            </footer>
          </form>
        </DialogPanel>
      </div>
    </Dialog>
  );
}
