import { useSupportContact } from "@/lib/useSupportContact";
import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { isAxiosError } from "axios";
import {
  ChefHat,
  ChevronDown,
  ConciergeBell,
  Eye,
  EyeOff,
  LoaderCircle,
  Pyramid,
  ShieldCheck,
  UserRound,
  Wallet,
  Wine,
} from "lucide-react";
import toast from "react-hot-toast";
import axiosInstance from "@/lib/axios";
import { CASHIER_DASHBOARD_PATHS, MANAGER_DASHBOARD_PATHS, STAFF_LOGIN_PATHS } from "@/lib/auth";
import type { RegionCode } from "@/config/regionConfig";
import logo from "@/assets/cleverbiz_full_logo.png";
import "./staff-login.css";

type Portal = keyof typeof STAFF_LOGIN_PATHS;
type LoginRole = "manager" | "staff" | "chef" | "bartender" | "cashier";

const portalLinks = [
  { id: "table-service", label: "Table Service" },
  { id: "qr", label: "QR" },
] as const;

const roles = {
  manager: { label: "Manager", icon: ShieldCheck },
  staff: { label: "Waiter", icon: UserRound },
  chef: { label: "Chef", icon: ChefHat },
  bartender: { label: "Bartender", icon: Wine },
  cashier: { label: "Cashier", icon: Wallet },
} as const;
const roleOptions = Object.keys(roles) as LoginRole[];

const loginRoleFor = (role: string): LoginRole | undefined => {
  if (role === "owner" || role === "manager") return "manager";
  if (role === "staff" || role === "chef" || role === "bartender" || role === "cashier") return role;
};

type LoginResponse = {
  access: string;
  refresh: string;
  user: {
    role: string;
    display_name?: string;
    first_name?: string;
    last_name?: string;
    username?: string;
    restaurants?: { id: number }[];
  };
};

type LoginError = {
  message: string;
  role?: LoginRole;
  canRecoverPassword?: boolean;
};

const ScreenAdminLogin = ({ portal = "qr", cashier = false }: { portal?: Portal; cashier?: boolean }) => {
  const navigate = useNavigate();
  const support = useSupportContact();
  const { pathname, search } = useLocation();
  const tableService = portal === "table-service";
  const showAzureHouse = new URLSearchParams(search).get("restaurant") === "azure-house-dubai";
  const [selectedRole, setSelectedRole] = useState<LoginRole>(
    () => cashier ? "cashier" : loginRoleFor(localStorage.getItem("adminRole") ?? "") ?? "manager",
  );
  const [country, setCountry] = useState<RegionCode>("UAE");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<LoginError | null>(null);
  const correctionRole = error?.role;

  function selectRole(role: LoginRole) {
    setSelectedRole(role);
    setError(null);
  }

  async function handleLogin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (loading) return;

    setError(null);
    setLoading(true);

    try {
      const { data: { access, refresh, user } } = await axiosInstance.post<LoginResponse>("/login/", {
        email: email.trim(),
        password,
      });
      const loginRole = loginRoleFor(user.role);
      if (loginRole !== selectedRole) {
        setError({
          message: loginRole
            ? `This account signs in as ${roles[loginRole].label}.`
            : "This account cannot sign in to the staff portal.",
          role: loginRole,
        });
        return;
      }

      localStorage.setItem("accessToken", access);
      localStorage.setItem("refreshToken", refresh);
      localStorage.setItem("userInfo", JSON.stringify(user));
      localStorage.setItem("adminRole", loginRole);
      localStorage.setItem("role", user.role);
      localStorage.removeItem("superAdminToken");
      localStorage.removeItem("superAdminAuth");
      sessionStorage.setItem("staffLoginPath", STAFF_LOGIN_PATHS[portal] + search);
      sessionStorage.removeItem("profile_synced");

      const restaurant = user.restaurants?.[0];
      if (restaurant) localStorage.setItem("restaurantId", String(restaurant.id));
      else localStorage.removeItem("restaurantId");

      const name = user.display_name || [user.first_name, user.last_name].filter(Boolean).join(" ") || user.username || "User";
      toast.success(`Welcome back, ${name}!`);
      const dashboard = {
        manager: tableService ? MANAGER_DASHBOARD_PATHS.ts : pathname === STAFF_LOGIN_PATHS.qr ? MANAGER_DASHBOARD_PATHS.qr : "/restaurant",
        staff: tableService ? "/ts/staffadmindashboard/floor" : "/staffadmindashboard",
        chef: tableService ? "/ts/chefadmindashboard/orders" : "/qr/chefadmindashboard/orders",
        bartender: tableService ? "/ts/stationadmindashboard/orders" : "/qr/stationadmindashboard/orders",
        cashier: tableService ? CASHIER_DASHBOARD_PATHS.ts : CASHIER_DASHBOARD_PATHS.qr,
      };
      navigate(dashboard[loginRole], { replace: true });
    } catch (failure) {
      const response = isAxiosError<{ detail?: unknown }>(failure) ? failure.response : undefined;
      const detail = response?.data?.detail;
      setError({
        message: typeof detail === "string" ? detail : "Sign-in failed. Please try again.",
        canRecoverPassword: response?.status === 401,
      });
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="staff-login" data-portal={portal}>
      <section className="staff-login-panel" aria-labelledby="staff-login-title">
        <div className="staff-login-card">
          <Link to="/" className="staff-login-home" aria-label="CleverBiz AI home">
            <img src={logo} alt="" />
          </Link>

          <nav className="staff-login-portals" aria-label="Ordering portal">
            {portalLinks.map(({ id, label }) => (
              <Link
                key={id}
                to={{ pathname: STAFF_LOGIN_PATHS[id], search }}
                aria-current={id === portal ? "page" : undefined}
                aria-disabled={loading || undefined}
                onClick={(event) => {
                  if (loading) event.preventDefault();
                  else setError(null);
                }}
              >
                {label}
              </Link>
            ))}
          </nav>

          <header className="staff-login-heading">
            <h1 id="staff-login-title">{tableService ? "Table Service" : "Sign in"}</h1>
            <p>Choose a role and continue</p>
          </header>

          <div className="staff-login-context">
            {tableService ? showAzureHouse && (
              <>
                <div className="staff-login-venue-logo" aria-hidden="true">
                  <Pyramid size={24} strokeWidth={1} />
                  <span>Azure House<small>Dining · Dubai</small></span>
                </div>
                <span>Azure House</span>
              </>
            ) : <span className="staff-login-powered">Powered by CleverBiz AI</span>}
          </div>

          <div className="staff-login-country">
            <label htmlFor="staff-login-country">Country</label>
            <div className="staff-login-control">
              <select
                id="staff-login-country"
                value={country}
                onChange={(event) => setCountry(event.target.value as RegionCode)}
                disabled={loading}
              >
                <option value="UAE">United Arab Emirates</option>
                <option value="UK">United Kingdom</option>
              </select>
              <ChevronDown size={15} aria-hidden="true" />
            </div>
          </div>

          <fieldset className="staff-login-roles" disabled={loading}>
            <legend>Role</legend>
            <div className="staff-login-role-grid">
              {roleOptions.map((role) => {
                const Icon = tableService && role === "staff" ? ConciergeBell : roles[role].icon;
                return (
                  <button type="button" key={role} aria-pressed={selectedRole === role} onClick={() => selectRole(role)}>
                    <Icon size={19} strokeWidth={1.8} aria-hidden="true" />
                    <span>{roles[role].label}</span>
                  </button>
                );
              })}
            </div>
          </fieldset>

          <form className="staff-login-form" onSubmit={handleLogin} aria-busy={loading}>
            <div className="staff-login-field">
              <label htmlFor="staff-login-email">Email</label>
              <input
                id="staff-login-email"
                type="email"
                autoComplete="username"
                placeholder="name@restaurant.com"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                disabled={loading}
                required
              />
            </div>

            <div className="staff-login-field">
              <label htmlFor="staff-login-password">Password</label>
              <div className="staff-login-control">
                <input
                  id="staff-login-password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  placeholder="Enter password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  disabled={loading}
                  required
                />
                <button
                  type="button"
                  className="staff-login-password-toggle"
                  data-has-value={Boolean(password)}
                  onClick={() => setShowPassword(!showPassword)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  disabled={loading}
                >
                  {showPassword ? <EyeOff size={15} aria-hidden="true" /> : <Eye size={15} aria-hidden="true" />}
                </button>
              </div>
            </div>

            {error && (
              <div className="staff-login-error" role="alert">
                <p>{error.message}</p>
                {correctionRole && <button type="button" onClick={() => selectRole(correctionRole)}>Use {roles[correctionRole].label}</button>}
                {error.canRecoverPassword && <Link to="/forgot-password">Forgot password?</Link>}
              </div>
            )}

            <button type="submit" className="staff-login-submit" disabled={loading}>
              {loading && <LoaderCircle className="staff-login-spinner" size={17} aria-hidden="true" />}
              {loading ? "Signing in…" : tableService ? "Continue" : "Sign in"}
            </button>
          </form>

          <p className="staff-login-contact">
            Don&apos;t have an account?{" "}
            {support ? <a href={support} target="_blank" rel="noopener noreferrer">Contact admin</a> : "Ask your manager for access."}
          </p>
          {tableService && <p className="staff-login-powered staff-login-footer">Powered by CleverBiz AI</p>}
        </div>
      </section>

      <aside className="staff-login-image" aria-hidden="true">
        <div className="staff-login-image-brand">
          <img src={logo} alt="" />
          <p>Restaurant service, made clear.</p>
        </div>
      </aside>
    </main>
  );
};

export default ScreenAdminLogin;
