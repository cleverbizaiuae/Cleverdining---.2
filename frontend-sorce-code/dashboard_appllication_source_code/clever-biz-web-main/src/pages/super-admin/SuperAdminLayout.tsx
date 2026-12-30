
import { useEffect } from "react";
import { Outlet, useNavigate, useLocation } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
    Boxes,
    Building2,
    ContactRound,
    FileBadge,
    LayoutDashboard,
    Link2,
    Package,
    Settings2,
    UserCircle,
    Users,
} from "lucide-react";
import { PortalShell } from "@/components/PortalShell";
import fullLogo from "../../assets/cleverbiz_full_logo.png";
import SuperAdminCurrencySelect from "./SuperAdminCurrencySelect";

// Create a client for Super Admin pages
const queryClient = new QueryClient({
    defaultOptions: {
        queries: {
            staleTime: 1000 * 60 * 5, // 5 minutes
            retry: 1,
        },
    },
});

const NAV_ITEMS = [
    { label: "Dashboard", to: "/superadmin", icon: LayoutDashboard, group: "Service" },
    { label: "Management", to: "/superadmin/management", icon: Users, group: "Team" },
    { label: "CRM", to: "/superadmin/crm", icon: ContactRound, group: "Guests" },
    { label: "Packages", to: "/superadmin/packages", icon: Package, group: "Venue" },
    { label: "Licences", to: "/superadmin/licences", icon: FileBadge, group: "Venue" },
    { label: "Inventory health", to: "/superadmin/inventory-health", icon: Boxes, group: "Venue" },
    { label: "Multi Location", to: "/superadmin/multi-location", icon: Building2, group: "Venue" },
    { label: "Integrations", to: "/superadmin/integrations", icon: Link2, group: "Growth" },
    { label: "Settings", to: "/superadmin/settings", icon: Settings2, group: "Growth" },
];
/** These pages show their own heading. */
const OWN_HEADING = ["Packages", "Licences", "Inventory health"];

const SuperAdminLayout = () => {
    const navigate = useNavigate();
    const { pathname } = useLocation();

    // --- Authentication Check ---
    useEffect(() => {
        const isAuth = localStorage.getItem("superAdminAuth");
        if (!isAuth) {
            navigate("/superadmin/login", { replace: true });
        }
    }, [navigate]);

    const handleLogout = () => {
        localStorage.removeItem("superAdminAuth");
        localStorage.removeItem("superAdminToken");
        navigate("/superadmin/login");
    };

    const title = NAV_ITEMS.find((item) => item.to === pathname)?.label ?? "Dashboard";
    return (
        <QueryClientProvider client={queryClient}>
            <PortalShell
                storageKey="superAdminSidebarCollapsed"
                items={NAV_ITEMS.map((item) => ({ ...item, active: item.to === pathname }))}
                brand={<img src={fullLogo} alt="CleverBiz AI" className="h-8 w-auto" />}
                compactBrand={<span aria-label="CleverBiz AI" className="flex h-10 w-10 items-center justify-center rounded-[6px] bg-[#0055FE] text-xl font-bold text-white">C</span>}
                title={title}
                actions={<SuperAdminCurrencySelect />}
                hideTitle={OWN_HEADING.includes(title)}
                profile={<>
                    <div className="hidden text-right sm:block"><p className="text-sm font-semibold text-slate-900">Hi, Admin</p><p className="text-xs font-medium text-[#0055FE]">Super Admin</p></div>
                    <UserCircle aria-hidden="true" className="h-10 w-10 text-slate-500" strokeWidth={1.5} />
                </>}
                contentClass="p-4 md:p-5 lg:p-6"
                footer={<footer className="py-6 text-center text-xs text-slate-400">Powered by CleverBiz AI</footer>}
                onLogout={handleLogout}
            >
                <Outlet />
            </PortalShell>
        </QueryClientProvider>
    );
};

export default SuperAdminLayout;
