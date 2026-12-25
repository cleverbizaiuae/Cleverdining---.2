import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router';
import axios from '../lib/axios';
import { Loader2 } from 'lucide-react';
import { isAxiosError } from 'axios';
import { readQrTableLink } from '../lib/qrTableLink';
import { getRegionConfig } from '../config/regionConfig';
import { cacheBrandConfigForRestaurant, getBrandSplashSessionKey } from '../lib/useBrandConfig';
import { clearGuestSessionStorage } from '../lib/guestSessionStorage';

export default function TableLanding({ legacyDeviceId }: { legacyDeviceId?: string }) {
    const { restaurantId, tableToken } = useParams();
    const [searchParams] = useSearchParams();
    const navigate = useNavigate();
    const payload = useMemo(
        () => legacyDeviceId ? { device_id: legacyDeviceId, restaurant_id: undefined } : readQrTableLink(searchParams, restaurantId, tableToken),
        [legacyDeviceId, searchParams, restaurantId, tableToken],
    );
    const [error, setError] = useState<{ message: string; staffMode?: boolean } | null>(null);

    useEffect(() => {
        const controller = new AbortController();
        const { signal } = controller;
        const resolveTable = async () => {
            if (!payload) {
                // No parameters provided. Keep an existing guest in the app
                // instead of showing the scan prompt after a refresh/history jump.
                if (localStorage.getItem('guest_session_token') || localStorage.getItem('userInfo')) {
                    navigate('/dashboard', { replace: true });
                }
                return;
            }

            try {
                const previousSessionToken = localStorage.getItem('guest_session_token');
                const candidateRestaurantId = payload.restaurant_id;
                const brandRequest = candidateRestaurantId
                    ? axios.get(`/api/brand-config/?restaurant_id=${encodeURIComponent(candidateRestaurantId)}`).catch(() => null)
                    : Promise.resolve(null);
                const [res, warmedBrand] = await Promise.all([
                    axios.post('/api/customer/qr/resolve-table/', payload, { signal }),
                    brandRequest,
                ]);

                if (signal.aborted) return;
                const { guest_session_id, session_token, table_id, table_name, table_number } = res.data;
                const resolvedRestaurantId = res.data.restaurant_id;
                const isNewGuestSession = previousSessionToken !== session_token;

                if (warmedBrand && String(candidateRestaurantId) === String(resolvedRestaurantId)) {
                    cacheBrandConfigForRestaurant(resolvedRestaurantId, warmedBrand.data);
                } else if (resolvedRestaurantId) {
                    try {
                        const brandResponse = await axios.get(
                            `/api/brand-config/?restaurant_id=${encodeURIComponent(resolvedRestaurantId)}`,
                        );
                        cacheBrandConfigForRestaurant(resolvedRestaurantId, brandResponse.data);
                    } catch {
                        // Branding remains on safe defaults until the background refresh succeeds.
                    }
                }

                if (signal.aborted) return;
                if (isNewGuestSession) {
                    clearGuestSessionStorage();
                    sessionStorage.removeItem(getBrandSplashSessionKey(resolvedRestaurantId));
                }

                // Store session token
                localStorage.setItem('guest_session_token', session_token);
                localStorage.setItem('guest_session_id', String(guest_session_id || ""));
                localStorage.setItem('restaurant_id', String(resolvedRestaurantId || ""));
                localStorage.setItem('device_id', String(table_id || ""));
                localStorage.setItem('table_name', table_name || `Table ${table_id}`);
                // CRITICAL FIX: Remove accessToken to prevent "Identity Crisis"
                // If we don't remove this, WebSocketContext might still try to authenticate as the Owner (Pranay)
                // instead of the Guest (Table 1), causing blue bubbles and confusion.
                localStorage.removeItem('accessToken');

                // Backend treats it as Invalid Token (401) if sent as Bearer.
                // Guest access relies on X-Guest-Session-Token header.

                // Construct and store userInfo
                const resolvedRegion =
                    String(res.data.restaurant_region || "UAE").toUpperCase() === "UK" ? "UK" : "UAE";
                const regionSettings = getRegionConfig(resolvedRegion);
                const userInfo = {
                    user: {
                        username: table_name || `Table ${table_id}`,
                        email: `${table_id}@guest.com`,
                        restaurants: [
                            {
                                id: res.data.restaurant_id, // Use validated ID from backend
                                table_name: table_name || `Table ${table_id}`,
                                table_number,
                                device_id: table_id,
                                guest_session_id,
                                resturent_name: res.data.restaurant_name || "Restaurant",
                                region: res.data.restaurant_region || resolvedRegion,
                                currency: res.data.restaurant_currency || regionSettings.currency,
                                timezone: res.data.restaurant_timezone || regionSettings.timezone,
                                country_code: res.data.restaurant_country_code || regionSettings.countryCode,
                                default_payment_provider:
                                    res.data.default_payment_provider || regionSettings.defaultPaymentProvider,
                            },
                        ],
                    },
                    role: "guest",
                };
                localStorage.setItem('userInfo', JSON.stringify(userInfo));
                localStorage.removeItem('cb_brand_config_cache');
                sessionStorage.removeItem('cb_splash_seen');

                // Redirect to home (Force reload to initialize WebSocket with new token)
                window.location.href = '/';
            } catch (err) {
                if (signal.aborted) return;
                const body = isAxiosError<{ error?: string; code?: string }>(err) ? err.response?.data : undefined;
                setError({ message: body?.error || "Unable to connect to your table. Please try again.", staffMode: body?.code === "staff_ordering" });
            }
        };

        void resolveTable();
        return () => controller.abort();
    }, [payload, navigate]);

    if (error) {
        return (
            <div className="flex flex-col items-center justify-center h-screen bg-gray-900 text-white p-4 text-center">
                <h1 className="text-xl mb-4 font-bold">{error.staffMode ? "Table Service" : "Connection failed"}</h1>
                <p className="mb-6 text-gray-300">{error.message}</p>
                {!error.staffMode && <button
                    onClick={() => window.location.reload()}
                    className="px-6 py-2 bg-orange-500 hover:bg-orange-600 rounded-full font-medium transition-colors"
                >
                    Retry connection
                </button>}
            </div>
        );
    }

    if (!payload) {
        return (
            <div className="flex flex-col items-center justify-center h-screen bg-gray-900 text-white p-6 text-center">
                <div className="w-16 h-16 bg-orange-500/10 rounded-full flex items-center justify-center mb-6 text-orange-500">
                    <svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><rect x="3" y="3" width="7" height="7"></rect><rect x="14" y="3" width="7" height="7"></rect><rect x="14" y="14" width="7" height="7"></rect><rect x="3" y="14" width="7" height="7"></rect></svg>
                </div>
                <h1 className="text-2xl font-bold mb-2">Welcome!</h1>
                <p className="text-gray-400 mb-8 max-w-xs">Please scan the QR code on your table to view the menu and order.</p>
                <div className="text-sm text-gray-500">
                    Need help? Ask a staff member.
                </div>
            </div>
        );
    }

    return (
        <div className="flex flex-col items-center justify-center h-screen bg-gray-900 text-white">
            <Loader2 className="w-8 h-8 animate-spin mb-4 text-orange-500" />
            <p>Connecting to table...</p>
        </div>
    );
}
