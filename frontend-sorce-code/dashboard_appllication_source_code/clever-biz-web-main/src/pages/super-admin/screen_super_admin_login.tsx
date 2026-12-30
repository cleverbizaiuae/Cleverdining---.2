import { useState, type FormEvent } from "react";
import { isAxiosError } from "axios";
import { useNavigate } from "react-router";
import { Lock, AlertCircle, Loader2 } from "lucide-react";
import axiosInstance from "../../lib/axios";
import logo from "../../assets/cleverbiz_full_logo.png"; // Updated Logo

const ScreenSuperAdminLogin = () => {
    const navigate = useNavigate();

    const [email, setEmail] = useState("");
    const [password, setPassword] = useState("");
    const [error, setError] = useState("");
    const [loading, setLoading] = useState(false);

    async function handleLogin(event: FormEvent<HTMLFormElement>) {
        event.preventDefault();
        if (loading) return;
        setError("");
        setLoading(true);

        try {
            const { data } = await axiosInstance.post<{ access: string }>("/superadmin/login/", {
                email: email.trim(), password,
            });
            for (const key of ["accessToken", "refreshToken", "userInfo", "adminRole", "role", "restaurantId"]) {
                localStorage.removeItem(key);
            }
            sessionStorage.removeItem("profile_synced");
            sessionStorage.removeItem("staffLoginPath");
            localStorage.setItem("superAdminToken", data.access);
            localStorage.setItem("superAdminAuth", "true");
            navigate("/superadmin", { replace: true });
        } catch (failure) {
            const detail = isAxiosError<{ detail?: unknown }>(failure) ? failure.response?.data?.detail : undefined;
            setError(typeof detail === "string" ? detail : "Sign-in failed. Please try again.");
        } finally {
            setLoading(false);
        }
    }

    return (
        <div className="min-h-screen flex flex-col items-center justify-center bg-gray-50/50 p-4 font-inter">
            {/* Card */}
            <div className="w-full max-w-md bg-white rounded-3xl shadow-[0_8px_30px_rgb(0,0,0,0.04)] p-8 text-center">

                {/* Logo & Header */}
                <div className="flex flex-col items-center mb-8">
                    <img src={logo} alt="CleverBiz AI" className="h-8 w-auto mb-6" />

                    <div className="w-12 h-12 bg-blue-50 rounded-2xl flex items-center justify-center mb-4 text-[#0055FE]">
                        <Lock size={24} strokeWidth={2.5} />
                    </div>

                    <h1 className="text-xl font-bold text-slate-900 mb-2">Super Admin sign in</h1>
                    <p className="text-sm text-slate-500 max-w-[260px]">
                        Sign in with your Super Admin account.
                    </p>
                </div>

                {/* Error Alert */}
                {error && (
                    <div role="alert" className="mb-6 bg-red-50 border border-red-100 rounded-xl p-3 flex items-center justify-center gap-2 text-red-600 text-xs font-medium animate-in fade-in slide-in-from-top-1">
                        <AlertCircle size={14} />
                        <span>{error}</span>
                    </div>
                )}

                <form onSubmit={handleLogin} className="space-y-6">
                    <label className="block space-y-2 text-left text-xs font-semibold text-slate-700">
                        <span>Email</span>
                        <input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)}
                            className="block h-12 w-full rounded-xl border border-slate-200 px-4 text-sm font-normal outline-none focus:border-[#0055FE]" />
                    </label>
                    <label className="block space-y-2 text-left text-xs font-semibold text-slate-700">
                        <span>Password</span>
                        <input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)}
                            className="block h-12 w-full rounded-xl border border-slate-200 px-4 text-sm font-normal outline-none focus:border-[#0055FE]" />
                    </label>

                    <button
                        type="submit"
                        disabled={loading}
                        className="w-full h-12 bg-[#0055FE] hover:bg-[#0047D1] disabled:bg-slate-200 disabled:text-slate-400 text-white font-semibold rounded-xl transition-all shadow-lg shadow-blue-500/20 active:scale-[0.98] flex items-center justify-center gap-2"
                    >
                        {loading ? <Loader2 className="animate-spin" size={20} /> : "Sign in"}
                    </button>

                    <button
                        type="button"
                        onClick={() => navigate('/')}
                        className="text-xs text-slate-400 hover:text-slate-600 font-medium transition-colors"
                    >
                        Back to Home
                    </button>
                </form>
            </div>
        </div>
    );
};

export default ScreenSuperAdminLogin;
