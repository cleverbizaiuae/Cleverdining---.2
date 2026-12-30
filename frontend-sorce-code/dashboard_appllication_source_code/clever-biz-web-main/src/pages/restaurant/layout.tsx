import { useEffect, useRef, useState, useContext, Suspense } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Outlet, useLocation, useNavigate } from 'react-router';
import axios from '@/lib/axios';
import type { BrandConfig } from '@/lib/useBrandConfig';
import { PortalShell } from '@/components/PortalShell';
import { WebSocketContext } from '@/hooks/WebSocketProvider';
import { useOwner } from '@/context/ownerContext';
import { getStaffLoginPath, MANAGER_DASHBOARD_BASES, MANAGER_DASHBOARD_PATHS } from '@/lib/auth';
import { inventoryPath, useInventoryFeature, useInventoryScope } from './inventory';
import StockBell from './StockBell';
import { portalLabels } from './tableService';
import {
  LayoutDashboard,
  ClipboardList,
  CalendarDays,
  MessageSquare,
  Users,
  Wallet,
  LayoutGrid,
  Palette,
  Sparkles,
  Boxes,
  BookOpen,
  ContactRound,
  RotateCcw,
  Building2,
  UserPlus,
  type LucideIcon,
} from 'lucide-react';
import toast from 'react-hot-toast';

// Assets
import fullLogo from "../../assets/cleverbiz_full_logo.png";

type MenuItem = {
  icon: LucideIcon;
  label: string;
  group: 'Service' | 'Team' | 'Guests' | 'Venue' | 'Growth';
  path: string;
  matchType: 'exact' | 'startsWith';
  roles: string[]; // Added roles property
};

type DashboardRole = "owner" | "manager" | "staff" | "chef" | "admin";

const SEGMENT_PRELOADERS: Record<string, () => Promise<unknown>> = {
  Dashboard: () => import("./screen_restaurant_dashboard"),
  Orders: () => import("./screen_restaurant_order_list"),
  Reservations: () => import("./screen_restaurant_reservations"),
  Messages: () => import("./screen_restaurant_chat"),
  Management: () => import("./screen_restaurant_management"),
  Tables: () => import("./screen_restaurant_devices"),
  Payments: () => import("./Payments"),
  "AI Upsell": () => import("./screen_restaurant_upsell"),
  Branding: () => import("../multilocation/screen_multilocation_branding"),
  Leads: () => import("./screen_restaurant_leads"),
};

const prefetchedSegments = new Set<string>();

const prefetchSegment = (label: string) => {
  if (prefetchedSegments.has(label)) return;
  prefetchedSegments.add(label);
  SEGMENT_PRELOADERS[label]?.().catch(() => {
    prefetchedSegments.delete(label);
  });
};

const MENU_ITEMS: MenuItem[] = [
  { icon: LayoutDashboard, label: 'Dashboard', group: 'Service', path: '', matchType: 'exact', roles: ['owner', 'manager'] },
  { icon: ClipboardList, label: 'Orders', group: 'Service', path: '/orders', matchType: 'startsWith', roles: ['owner', 'manager', 'staff', 'chef'] },
  { icon: CalendarDays, label: 'Reservations', group: 'Service', path: '/reservations', matchType: 'startsWith', roles: ['owner', 'manager', 'staff'] },
  { icon: MessageSquare, label: 'Messages', group: 'Team', path: '/messages', matchType: 'startsWith', roles: ['owner', 'manager', 'staff', 'chef'] },
  { icon: Users, label: 'Management', group: 'Team', path: '/management', matchType: 'startsWith', roles: ['owner', 'manager'] },
  { icon: ContactRound, label: 'Customers', group: 'Guests', path: '/crm', matchType: 'startsWith', roles: ['owner', 'manager'] },
  { icon: UserPlus, label: 'Leads', group: 'Guests', path: '/leads', matchType: 'startsWith', roles: ['owner', 'manager'] },
  { icon: LayoutGrid, label: 'Tables', group: 'Venue', path: '/devices', matchType: 'startsWith', roles: ['owner', 'manager'] },
  { icon: RotateCcw, label: 'Refunds', group: 'Venue', path: '/refunds', matchType: 'startsWith', roles: ['owner', 'manager'] },
  { icon: Wallet, label: 'Payments', group: 'Venue', path: '/payments', matchType: 'startsWith', roles: ['owner', 'manager'] },
  { icon: Building2, label: 'Locations', group: 'Venue', path: '/multilocation', matchType: 'startsWith', roles: ['owner', 'manager'] },
  { icon: Sparkles, label: 'AI Upsell', group: 'Growth', path: '/ai-upsell', matchType: 'startsWith', roles: ['owner', 'manager'] },
  { icon: Palette, label: 'Branding', group: 'Growth', path: '/branding', matchType: 'startsWith', roles: ['owner', 'manager'] },
];

const ROLE_ALIASES: Record<string, DashboardRole> = {
  owner: "owner",
  manager: "manager",
  staff: "staff",
  chef: "chef",
  admin: "admin",
  "owner user": "owner",
  restaurant_owner: "owner",
  "restaurant owner": "owner",
  "manager user": "manager",
  restaurant_manager: "manager",
  "restaurant manager": "manager",
  "admin user": "manager",
};

const normalizeDashboardRole = (roleValue: unknown): DashboardRole | "" => {
  const key = String(roleValue || "").trim().toLowerCase();
  if (!key) return "";
  return ROLE_ALIASES[key] || "";
};

const resolveSidebarRole = (user: any, pathname: string): DashboardRole => {
  const candidates = [
    user?.role,
    user?.user?.role,
    user?.profile?.role,
    localStorage.getItem("adminRole"),
    localStorage.getItem("role"),
  ];

  for (const roleCandidate of candidates) {
    const normalized = normalizeDashboardRole(roleCandidate);
    if (normalized) return normalized;
  }

  if (pathname.startsWith("/chef")) return "chef";
  if (pathname.startsWith("/staff")) return "staff";
  return "manager";
};

const RestaurantLayout = () => {
  const [profileOpen, setProfileOpen] = useState(false);
  const { unreadTableCount = 0 } = useContext(WebSocketContext) || {};
  const { fetchMembers, fetchAllDevices, fetchDeviceStats } = useOwner();
  const dataPrefetchedRef = useRef<Set<string>>(new Set());
  const location = useLocation();
  const navigate = useNavigate();

  // Get User Info
  const userStr = localStorage.getItem("userInfo");
  const user = userStr ? JSON.parse(userStr) : { username: "Manager", role: "manager" };
  const currentRole = resolveSidebarRole(user, location.pathname);
  const displayUser = user?.user || user || {};
  const fullName = [displayUser?.first_name, displayUser?.last_name]
    .filter(Boolean)
    .join(" ")
    .trim();
  const username = String(displayUser?.display_name || fullName || displayUser?.username || user?.username || "Manager");
  const roleLabel = currentRole === "owner" ? "Manager" : currentRole;

  // Determine Base Path based on current URL
  const isStaffAliasDashboard = location.pathname.startsWith('/staffadmindashboard');
  const isChefAliasDashboard = location.pathname.startsWith('/chefadmindashboard');
  const isStaffDashboard = isStaffAliasDashboard || location.pathname.startsWith('/staff');
  const isChefDashboard = isChefAliasDashboard || location.pathname.startsWith('/chef');
  let basePath = MANAGER_DASHBOARD_BASES.find(path => location.pathname === path || location.pathname.startsWith(path + '/')) ?? '/restaurant';
  if (isStaffAliasDashboard) basePath = '/staffadmindashboard';
  else if (isStaffDashboard) basePath = '/staff';
  if (isChefAliasDashboard) basePath = '/chefadmindashboard';
  else if (isChefDashboard) basePath = '/chef';

  const handleLogout = () => {
    localStorage.clear();
    toast.success("Logged out successfully");
    navigate(getStaffLoginPath('/adminlogin'), { replace: true });
  };

  const pathOf = (item: MenuItem) => item.path === '/multilocation' || /^\/(?:ts|qr)\//.test(item.path) ? item.path : `${basePath}${item.path}`;

  const isActive = (item: MenuItem) => {
    if (item.path === '/ai-upsell' && location.pathname.startsWith(`${basePath}/upsell`)) return true;
    // Staff and chefs open on their orders.
    if ((isStaffDashboard || isChefDashboard) && location.pathname === basePath) return item.path === '/orders';
    return item.matchType === 'exact' ? location.pathname === pathOf(item) : location.pathname.startsWith(pathOf(item));
  };

  const inventoryPortal = getStaffLoginPath().startsWith('/ts/') ? 'ts' : 'qr';
  const inventoryAccess = useInventoryScope(inventoryPortal);
  const inventory = useInventoryFeature(inventoryAccess.scope, ['owner', 'manager', 'chef', 'bartender'].includes(currentRole));
  const inventoryUrl = inventoryPath(inventoryPortal, currentRole);
  const filteredItems = MENU_ITEMS.filter(item => item.roles.includes(currentRole)).map(item =>
    item.path === '/orders' && inventoryPortal === 'ts' && (currentRole === 'owner' || currentRole === 'manager')
      ? { ...item, path: `${MANAGER_DASHBOARD_PATHS.ts}/orders` } : item);
  if (inventory.data?.enabled) {
    const stock: MenuItem[] = [
      { icon: Boxes, label: 'Inventory', group: 'Venue', path: inventoryUrl, matchType: 'exact', roles: [] },
      { icon: BookOpen, label: 'Recipes', group: 'Venue', path: inventoryUrl.replace(/inventory$/, 'recipes'), matchType: 'exact', roles: [] },
    ];
    const tables = filteredItems.findIndex(item => item.label === 'Tables');
    filteredItems.splice(tables < 0 ? filteredItems.length : tables + 1, 0, ...stock);
  }
  const title = filteredItems.find(isActive)?.label ?? 'Dashboard';

  const { restaurantId } = inventoryAccess.scope;
  const brand = useQuery({
    // Saving on the Branding page refreshes every query that starts with this key.
    queryKey: ['brand-config', 'shell', restaurantId ?? null],
    queryFn: async ({ signal }) => (await axios.get<Partial<BrandConfig>>('/api/brand-config/', { signal, params: { restaurant_id: restaurantId } })).data,
    staleTime: 5 * 60 * 1000, retry: false,
  });
  const restaurantName = brand.data?.restaurantName || displayUser?.restaurants?.[0]?.resturent_name || 'Restaurant';

  useEffect(() => {
    const connection = (navigator as Navigator & {
      connection?: { saveData?: boolean; effectiveType?: string };
    }).connection;

    if (connection?.saveData || /2g/i.test(connection?.effectiveType || "")) {
      return;
    }

    // Warm route chunks after the active page has had time to render. This
    // keeps the initial request path lean while making later sidebar clicks fast.
    const timer = window.setTimeout(() => {
      filteredItems.forEach((item) => prefetchSegment(item.label));
    }, 2000);

    return () => window.clearTimeout(timer);
  }, [currentRole]); // eslint-disable-line react-hooks/exhaustive-deps

  const prefetchSegmentData = (label: string) => {
    if (dataPrefetchedRef.current.has(label)) return;
    dataPrefetchedRef.current.add(label);
    if (label === "Management") {
      fetchMembers().catch(() => dataPrefetchedRef.current.delete(label));
    }
    if (label === "Tables") {
      Promise.all([fetchDeviceStats(), fetchAllDevices()]).catch(() => dataPrefetchedRef.current.delete(label));
    }
  };

  const initial = username.charAt(0).toUpperCase();
  return (
    <PortalShell
      storageKey="adminSidebarCollapsed"
      items={filteredItems.map(item => ({
        label: item.label, icon: item.icon, group: item.group, to: pathOf(item), active: isActive(item),
        // Counts tables that are waiting, not every single message.
        unread: item.label === 'Messages' ? unreadTableCount : 0,
        onPreload: () => { prefetchSegment(item.label); prefetchSegmentData(item.label); },
      }))}
      brand={<>
        <img src={brand.data?.logoUrl || fullLogo} alt={brand.data?.logoUrl ? restaurantName : 'CleverBiz AI'} className="max-h-10 w-auto max-w-full object-contain" />
        <p className="mt-2 truncate text-xs font-semibold text-slate-700">{restaurantName}</p>
        <p className="mt-0.5 text-xs text-slate-400">Powered by CleverBiz AI</p>
      </>}
      compactBrand={<span aria-label={restaurantName} className="flex h-10 w-10 items-center justify-center overflow-hidden rounded-[6px] border border-slate-200 bg-slate-50 text-sm font-semibold text-slate-700">
        {brand.data?.logoUrl ? <img src={brand.data.logoUrl} alt="" className="h-full w-full object-contain p-1" /> : restaurantName.charAt(0).toUpperCase()}</span>}
      person={{ name: username, role: roleLabel }}
      title={title}
      hideTitle={title === 'Inventory' || title === 'Recipes'}
      systemLabel={portalLabels[inventoryPortal]}
      actions={inventory.data?.enabled && <StockBell key={`${restaurantId}:${inventoryAccess.scope.userId}`} scope={inventoryAccess.scope} inventoryUrl={inventoryUrl} />}
      profile={<>
        <div className="hidden text-right sm:block"><p className="text-sm font-semibold text-slate-900">Welcome, {username}</p><p className="text-xs font-medium capitalize text-[#0055FE]">{roleLabel}</p></div>
        <div className="relative" onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setProfileOpen(false); }}
          onKeyDown={(event) => { if (event.key === 'Escape') setProfileOpen(false); }}>
          <button type="button" aria-label="Open profile menu" aria-expanded={profileOpen} onClick={() => setProfileOpen(value => !value)}
            className="flex h-10 w-10 items-center justify-center rounded-[6px] border border-slate-200 bg-white text-sm font-semibold text-slate-500 hover:bg-slate-50">{initial}</button>
          {profileOpen && <div className="portal-menu"><p className="truncate text-sm font-semibold text-slate-900">{username}</p><p className="text-xs capitalize text-slate-500">{roleLabel}</p><p className="mt-1 text-xs text-slate-500">{portalLabels[inventoryPortal]}</p></div>}
        </div>
      </>}
      contentClass="p-4 sm:p-6 lg:p-8"
      onLogout={handleLogout}
    >
      <Suspense fallback={
        <div className="flex h-[calc(100vh-140px)] items-center justify-center">
          <div className="h-8 w-8 animate-spin rounded-full border-b-2 border-[#0055FE]"></div>
        </div>
      }>
        <Outlet />
      </Suspense>
    </PortalShell>
  );
};

export default RestaurantLayout;
