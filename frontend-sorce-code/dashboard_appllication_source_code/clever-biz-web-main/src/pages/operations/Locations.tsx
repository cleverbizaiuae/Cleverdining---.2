import { Billing } from "./Billing";
import { useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { useGroup, path, type Site } from "./useGroup";
import { errorText } from "../restaurant/tableService";
import {
  button,
  card,
  field,
  grid,
  heading,
  primary,
  useWrite,
  values,
} from "./common";

function LocationEditor({ site }: { site?: Site }) {
  const { save, busy, message } = useWrite();
  const navigate = useNavigate();
  const url = site ? path + "locations/" + site.id + "/" : path;
  const [removing, setRemoving] = useState(false);
  return (
    <form
      className={card}
      onSubmit={(e) => {
        const data = values(e);
        save(
          {
            method: site ? "patch" : "post",
            url,
            data: { ...data, region: site?.region ?? data.region },
          },
          {
            onSuccess: (result) => {
              if (!site) navigate("/multilocation/locations/" + result.id);
            },
          },
        );
      }}
    >
      <h2 className={heading}>{site ? "Edit location" : "New location"}</h2>
      <div className={grid}>
        <label>
          Location name
          <input
            className={field}
            name="name"
            required
            maxLength={120}
            defaultValue={site?.name}
          />
        </label>
        <label>
          Street address
          <input
            className={field}
            name="address"
            required
            maxLength={250}
            defaultValue={site?.address}
          />
        </label>
        <label>
          Phone
          <input
            className={field}
            name="phone"
            required
            type="tel"
            pattern="[+]?[0-9]{7,18}"
            title="7 to 18 digits, optionally starting with +"
            defaultValue={site?.phone}
          />
        </label>
        <label>
          Region
          <select
            aria-label="Region"
            className={field}
            name="region"
            defaultValue={site?.region}
            disabled={!!site}
          >
            <option value="UAE">UAE</option>
            <option value="UK">UK</option>
            <option value="IE">Ireland</option>
            <option value="GH">Ghana</option>
          </select>
        </label>
        <label>
          Ordering
          <select
            aria-label="Ordering"
            className={field}
            name="mode"
            defaultValue={site?.mode}
          >
            <option value="both">Both portals</option>
            <option value="staff">Table Service</option>
            <option value="qr">QR</option>
          </select>
        </label>
      </div>
      <div className="flex flex-wrap gap-3">
        <button className={primary} disabled={busy}>
          {site ? "Save location" : "Create location"}
        </button>
        <Link className={button} to="/multilocation/locations">
          Back to locations
        </Link>
        {site && (
          <button
            type="button"
            className={button + " text-red-700"}
            onClick={() => setRemoving(!removing)}
          >
            {removing ? "Cancel removal" : "Remove location"}
          </button>
        )}
      </div>
      {site && removing && (
        <div className="space-y-2 rounded-lg bg-red-50 p-3">
          <p>
            Remove {site.name}? Only empty locations created in this group can
            be removed. This cannot be undone.
          </p>
          <button
            type="button"
            disabled={busy}
            className={button}
            onClick={() =>
              save(
                { method: "delete", url },
                { onSuccess: () => navigate("/multilocation/locations") },
              )
            }
          >
            Confirm removal
          </button>
        </div>
      )}
      {message}
    </form>
  );
}

export default function Locations() {
  const { locationId } = useParams();
  const section = useLocation().pathname.split("/")[2];
  const { data, error } = useGroup();
  const { save, busy, message } = useWrite();
  if (error) return <p role="alert">{errorText(error)}</p>;
  if (!data) return <p>Loading locations…</p>;
  const site = data.locations.find((s) => String(s.id) === locationId);
  if (locationId && locationId !== "new" && !site)
    return <p>Location unavailable.</p>;
  if (
    !data.enabled &&
    (locationId === "new" ||
      ["branding", "staff", "activity"].includes(section))
  )
    return (
      <p className={card}>
        Group management requires an enabled group owner account.
      </p>
    );
  if (section === "branding")
    return (
      <form
        className={card}
        onSubmit={(e) => save({ method: "patch", url: path, data: values(e) })}
      >
        <h2 className={heading}>Group branding</h2>
        <p>
          New locations inherit the colour and tagline. Existing locations keep
          their own branding.
        </p>
        <div className={grid}>
          <label>
            Group name
            <input
              className={field}
              name="name"
              defaultValue={data.name}
              maxLength={120}
              required
            />
          </label>
          <label>
            Tagline
            <input
              className={field}
              name="tagline"
              defaultValue={data.tagline}
              maxLength={180}
            />
          </label>
          <label>
            Primary colour
            <input
              type="color"
              className={field + " h-12"}
              name="color"
              defaultValue={data.color}
            />
          </label>
        </div>
        <button className={primary} disabled={busy}>
          Save branding
        </button>
        {message}
      </form>
    );
  if (section === "staff")
    return (
      <section className={card}>
        <h2 className={heading}>Team directory</h2>
        <p>
          Team changes require verified invitations. Group invitations are
          unavailable.
        </p>
        {data.staff.map((m) => (
          <div
            key={m.id}
            className="flex flex-wrap justify-between gap-2 border-t border-slate-100 pt-3"
          >
            <strong>{m.name}</strong>
            <span>
              {m.role} · {m.location} · {m.active ? "Active" : "Inactive"}
            </span>
          </div>
        ))}
        {!data.staff.length && <p>No assigned staff.</p>}
      </section>
    );
  if (section === "activity")
    return (
      <section className={card}>
        <h2 className={heading}>Recent activity</h2>
        {data.activity.map((a, i) => (
          <p key={i}>
            {a.action} · {a.restaurant__resturent_name}{" "}
            {new Date(a.created_at).toLocaleString()}
          </p>
        ))}
        {!data.activity.length && <p>No group events yet.</p>}
      </section>
    );
  if (locationId === "new") return <LocationEditor key="new" />;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className={heading + " break-words"}>{site?.name ?? data.name}</h2>
        <div className="flex flex-wrap gap-2">
          <Link to="/multilocation/reports" className={button}>
            Performance reports
          </Link>
          {data.enabled && !site && (
            <Link to="/multilocation/locations/new" className={primary}>
              Add location
            </Link>
          )}
        </div>
      </div>
      {!data.enabled && (
        <p className="text-sm">
          Read-only access to assigned locations. Super Admin can enable group
          management for owners.
        </p>
      )}
      <div className={grid}>
        {(site ? [site] : data.locations).map((s) => (
          <article className={card} key={s.id}>
            <strong>{s.name}</strong>
            <p>
              {s.address} · {s.region}
              <br />
              {s.phone}
            </p>
            <p>
              {s.state} ·{" "}
              {s.mode === "both"
                ? "Both portals"
                : s.mode === "staff"
                  ? "Table Service"
                  : "QR"}
            </p>
            <Billing row={s} />
            {!site && (
              <Link className={button} to={"/multilocation/locations/" + s.id}>
                View location
              </Link>
            )}
          </article>
        ))}
      </div>
      {site && data.enabled && <LocationEditor key={site.id} site={site} />}
      {site && (
        <p className="text-sm text-slate-600">
          External Places analysis is unavailable. No provider request has been
          sent.
        </p>
      )}
    </div>
  );
}
