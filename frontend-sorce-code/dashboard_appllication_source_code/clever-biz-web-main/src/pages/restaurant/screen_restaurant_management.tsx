/* eslint-disable @typescript-eslint/no-explicit-any */
import { useOwner } from "@/context/ownerContext";
import { useEffect, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { useRestaurantContext } from "@/lib/useRestaurantContext";
import { invalidateApiCache } from "@/lib/requestCache";
import {
  Search,
  Plus,
  Pencil,
  Key,
  Trash2,
  MoreHorizontal,
  X,
  ShieldCheck,
  User
} from "lucide-react";
import axiosInstance from "@/lib/axios";
import toast from "react-hot-toast";

// --- COMPONENTS ---

const Modal = ({ isOpen, onClose, title, children, maxWidth = "max-w-md" }: any) => {
  if (!isOpen) return null;
  return (
    <div
      role="dialog"
      aria-modal="true"
      className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4 py-8 backdrop-blur-sm animate-fadeIn overflow-y-auto"
    >
      <div className={`bg-white rounded-2xl w-full ${maxWidth} p-7 shadow-2xl scale-100 animate-scaleIn my-auto max-h-[90vh] overflow-y-auto`}>
        <div className="flex justify-between items-center mb-6 sticky top-0 bg-white pb-2 -mt-2 pt-2">
          <h3 className="text-xl font-bold text-slate-900">{title}</h3>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 rounded-lg hover:bg-slate-50 p-1 transition-colors">
            <X size={20} />
          </button>
        </div>
        {children}
      </div>
    </div>
  )
};

const ScreenRestaurantManagement = () => {
  const { restaurantId } = useRestaurantContext();
  const { data: restaurantSettings } = useQuery({
    queryKey: ["team-restaurant-settings", restaurantId],
    queryFn: async () => (await axiosInstance.get<{ has_bar?: boolean }>("/owners/restaurant-settings/", { params: { restaurant_id: restaurantId } })).data,
    refetchInterval: 30000,
  });
  const hasBar = restaurantSettings?.has_bar === true;
  const {
    members,
    membersSearchQuery,
    fetchMembers,
    createMember,
    updateMemberStatus,
    setMembersSearchQuery,
    setMembers,
  } = useOwner();

  // State
  const [isAddModalOpen, setIsAddModalOpen] = useState(false);
  const [isEditModalOpen, setIsEditModalOpen] = useState(false);
  const [isPasswordModalOpen, setIsPasswordModalOpen] = useState(false);
  const [isDeleteModalOpen, setIsDeleteModalOpen] = useState(false);

  const [selectedMember, setSelectedMember] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  // Form States (Simple controlled inputs for speed)
  const [formData, setFormData] = useState({
    name: "",
    email: "",
    password: "",
    passcode: "",
    role: "staff",
  });
  const [createErrors, setCreateErrors] = useState({
    name: "",
    email: "",
    password: "",
  });

  const [passwordData, setPasswordData] = useState({
    oldPassword: "",
    newPassword: "",
    confirmPassword: ""
  });
  const [passwordErrors, setPasswordErrors] = useState<Record<string, string>>({});
  // Effects
  useEffect(() => {
    invalidateApiCache("chef-staff");
    fetchMembers();
  }, [fetchMembers, hasBar]);

  const handleSearch = (e: any) => {
    setMembersSearchQuery(e.target.value);
    // Debounce is handled in context or we can add here if needed, context usually handles it
    // fetchMembers(e.target.value); 
  };

  // Handlers
  const openEditModal = (member: any) => {
    setSelectedMember(member);
    setFormData({
      name: member.first_name || "", // Assuming backend uses first_name/last_name or name
      email: member.email || "", // Add email
      password: "",
      passcode: "",
      role: member.role || "staff"
    });
    setIsEditModalOpen(true);
  };

  const openPasswordModal = (member: any) => {
    setSelectedMember(member);
    setPasswordData({ oldPassword: "", newPassword: "", confirmPassword: "" });
    setPasswordErrors({});
    setIsPasswordModalOpen(true);
  };

  const openDeleteModal = (member: any) => {
    setSelectedMember(member);
    setIsDeleteModalOpen(true);
  };

  // API Actions
  const validateCreateForm = () => {
    const errors = {
      name: formData.name.trim() ? "" : "Name is required.",
      email: formData.email.trim() ? "" : "Email is required.",
      password: formData.password ? "" : "Password is required.",
    };

    if (formData.email.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(formData.email.trim())) {
      errors.email = "Enter a valid email address.";
    }

    setCreateErrors(errors);
    return !Object.values(errors).some(Boolean);
  };

  const clearCreateError = (field: keyof typeof createErrors) => {
    setCreateErrors((current) => current[field] ? { ...current, [field]: "" } : current);
  };

  const handleCreateSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!validateCreateForm()) {
      toast.error("Please complete the required fields.");
      return;
    }

    setLoading(true);
    try {
      // Create FormData properly
      const data = new FormData();
      data.append("first_name", formData.name.trim()); // Send name as first_name
      data.append("email", formData.email.trim()); // Append email
      data.append("username", formData.email.trim()); // Use email as username
      data.append("password", formData.password);
      data.append("role", formData.role);
      if (formData.role === "cashier") data.append("passcode", formData.passcode);

      await createMember(data);

      // toast.success("Member created successfully"); // Handled in context
      setIsAddModalOpen(false);
      setFormData({
        name: "",
        email: "",
        password: "",
      passcode: "",
        role: "staff",
      });
      setCreateErrors({ name: "", email: "", password: "" });
      fetchMembers();
    } catch (error: any) {
      console.error(error);
      // toast handled in context

    } finally {
      setLoading(false);
    }
  };

  const handleEditSubmit = async () => {
    if (!selectedMember) return;
    setLoading(true);
    try {
      await axiosInstance.patch(`/owners/chef-staff/${selectedMember.id}/`, {
        first_name: formData.name, // Will be mapped to user.first_name via serializer
        // username: formData.email, // Use email as username if needed, but usually email is immutable or separate. 
        // For now, let's assuming removing it from payload relies on existing username or separate email update if changed.
        // User requested removing username field.
        role: formData.role,
        ...(formData.role === "cashier" && formData.passcode ? { passcode: formData.passcode } : {}),
      });
      invalidateApiCache("chef-staff");
      setMembers(current => current.map(member => member.id === selectedMember.id
        ? { ...member, first_name: formData.name, role: formData.role }
        : member));
      toast.success("Member updated successfully");
      setIsEditModalOpen(false);
      await fetchMembers();
    } catch (error) {
      console.error("Update failed", error);
      toast.error("Failed to update member");
    } finally {
      setLoading(false);
    }
  };

  const handlePasswordSubmit = async () => {
    if (!selectedMember) return;
    const errors: Record<string, string> = {};
    if (!passwordData.oldPassword.trim()) errors.oldPassword = "Old password is required.";
    if (!passwordData.newPassword.trim()) errors.newPassword = "New password is required.";
    if (!passwordData.confirmPassword.trim()) errors.confirmPassword = "Please confirm the new password.";
    if (passwordData.newPassword && passwordData.confirmPassword && passwordData.newPassword !== passwordData.confirmPassword) {
      errors.confirmPassword = "Passwords do not match.";
    }
    if (Object.keys(errors).length > 0) {
      setPasswordErrors(errors);
      toast.error(errors.oldPassword || errors.newPassword || errors.confirmPassword);
      return;
    }
    setPasswordErrors({});
    setLoading(true);
    try {
      await axiosInstance.post(`/owners/chef-staff/${selectedMember.id}/change-password/`, {
        old_password: passwordData.oldPassword,
        new_password: passwordData.newPassword
      });
      toast.success("Password changed successfully");
      setIsPasswordModalOpen(false);
    } catch (error: any) {
      console.error("Password change failed", error);
      const oldPasswordError = error.response?.data?.old_password?.[0];
      const newPasswordError = error.response?.data?.new_password?.[0];
      if (oldPasswordError || newPasswordError) {
        setPasswordErrors({
          ...(oldPasswordError ? { oldPassword: oldPasswordError } : {}),
          ...(newPasswordError ? { newPassword: newPasswordError } : {}),
        });
      }
      toast.error(oldPasswordError || newPasswordError || error.response?.data?.error || "Failed to change password");
    } finally {
      setLoading(false);
    }
  };

  const handleDeleteSubmit = async () => {
    if (!selectedMember) return;
    setLoading(true);
    try {
      await axiosInstance.delete(`/owners/chef-staff/${selectedMember.id}/`);
      toast.success("Member deleted successfully");
      setIsDeleteModalOpen(false);
      fetchMembers();
    } catch (error) {
      console.error("Delete failed", error);
      toast.error("Failed to delete member");
    } finally {
      setLoading(false);
    }
  };


  return (
    <div className="flex flex-col gap-6 font-inter">
      {/* Header */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex flex-col sm:flex-row justify-between items-center gap-4">
          <h2 className="text-base font-semibold text-slate-900 flex items-center gap-2">
            <ShieldCheck className="text-[#0055FE]" size={24} />
            Team Management
          </h2>

          <div className="flex flex-col items-stretch min-[470px]:flex-row min-[470px]:items-center gap-3 w-full sm:w-auto">
            <div className="relative min-w-0 flex-1 sm:w-64">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-[#0055FE]" size={16} />
              <input
                type="text"
                placeholder="Search by name or username"
                className="w-full h-9 pl-10 pr-4 bg-white border border-slate-200 rounded-lg text-sm text-slate-900 outline-none focus:border-[#0055FE] focus:ring-2 focus:ring-[#0055FE]/10"
                value={membersSearchQuery}
                onChange={handleSearch}
              />
            </div>
            <button
              onClick={() => {
                setFormData({ name: "", email: "", password: "", passcode: "", role: "staff" });
                setCreateErrors({ name: "", email: "", password: "" });
                setIsAddModalOpen(true);
              }}
              className="h-9 bg-[#0055FE] hover:bg-[#0047D1] text-white px-4 rounded-lg text-sm font-medium flex items-center justify-center gap-2 transition-colors shadow-lg shadow-blue-500/20 whitespace-nowrap"
            >
              <Plus size={16} />
              Add Member
            </button>
          </div>
        </div>

        {/* Desktop Table View */}
        <div className="hidden md:block overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead className="bg-slate-50 text-slate-600 uppercase text-xs font-semibold tracking-wider border-b border-slate-200">
              <tr>
                <th className="px-6 py-4">Name</th>
                <th className="px-6 py-4">Username</th>
                <th className="px-6 py-4">Role</th>
                <th className="px-6 py-4 text-center">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {members.length > 0 ? (
                members.filter((member) => hasBar || member.role !== "bartender").map((member: any) => (
                  <tr key={member.id} className="hover:bg-slate-50/50 transition-colors group">
                    <td className="px-6 py-4">
                      <div className="flex items-center gap-3">
                        <div className="w-8 h-8 rounded-full bg-slate-100 flex items-center justify-center text-slate-500 font-bold border border-slate-200">
                          {member.first_name ? member.first_name[0].toUpperCase() : <User size={14} />}
                        </div>
                        <span className="font-medium text-slate-900">{member.first_name} {member.last_name}</span>
                      </div>
                    </td>
                    <td className="px-6 py-4 text-slate-600 text-sm">{member.username}</td>
                    <td className="px-6 py-4">
                      <span className="px-2.5 py-1 rounded-full text-[10px] font-bold uppercase tracking-wide bg-[#0055FE]/10 text-[#0055FE]">
                        {member.role}
                      </span>
                    </td>
                    <td className="px-6 py-4 text-center">
                      <div className="flex items-center justify-center gap-2">
                        <button data-testid="edit-member" onClick={() => openEditModal(member)} className="p-1.5 text-[#0055FE] hover:bg-[#0055FE]/10 rounded transition-colors" title="Edit">
                          <Pencil size={16} />
                        </button>
                        <button onClick={() => openPasswordModal(member)} className="p-1.5 text-[#0055FE] hover:bg-[#0055FE]/10 rounded transition-colors" title="Change Password">
                          <Key size={16} />
                        </button>
                        <button data-testid="delete-btn" onClick={() => openDeleteModal(member)} className="p-1.5 text-red-500 hover:bg-red-50 rounded transition-colors" title="Delete">
                          <Trash2 size={16} />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={4} className="px-6 py-12 text-center text-slate-400">
                    No team members found
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {/* Mobile Card View */}
        <div className="md:hidden divide-y divide-slate-100 bg-white">
          {members.length > 0 ? (
            members.filter((member) => hasBar || member.role !== "bartender").map((member: any) => (
              <div key={member.id} className="p-4 hover:bg-slate-50/50 transition-colors">
                <div className="flex items-start justify-between mb-3">
                  <div className="flex items-center gap-3">
                    <div className="w-10 h-10 rounded-full bg-slate-100 flex items-center justify-center text-slate-500 font-bold text-lg border border-slate-200">
                      {member.first_name ? member.first_name[0].toUpperCase() : <User size={18} />}
                    </div>
                    <div>
                      <h4 className="font-bold text-slate-900">{member.first_name} {member.last_name}</h4>
                      <p className="text-xs text-slate-500">{member.username}</p>
                    </div>
                  </div>
                  <span className="px-2.5 py-1 rounded-full text-[10px] font-bold uppercase tracking-wide bg-[#0055FE]/10 text-[#0055FE]">
                    {member.role}
                  </span>
                </div>

                <div className="flex justify-end gap-2 mt-4 pt-3 border-t border-slate-50">
                  <button data-testid="edit-member" onClick={() => openEditModal(member)} className="p-2 text-[#0055FE] bg-[#0055FE]/5 rounded-lg hover:bg-[#0055FE]/10 transition-colors flex-1 flex justify-center">
                    <Pencil size={16} />
                  </button>
                  <button onClick={() => openPasswordModal(member)} className="p-2 text-[#0055FE] bg-[#0055FE]/5 rounded-lg hover:bg-[#0055FE]/10 transition-colors flex-1 flex justify-center">
                    <Key size={16} />
                  </button>
                  <button data-testid="delete-btn" onClick={() => openDeleteModal(member)} className="p-2 text-red-500 bg-red-50 rounded-lg hover:bg-red-100 transition-colors flex-1 flex justify-center">
                    <Trash2 size={16} />
                  </button>
                </div>
              </div>
            ))
          ) : (
            <div className="p-12 text-center text-slate-400">No team members found</div>
          )}
        </div>
      </div>

      {/* --- MODALS --- */}

      {/* Add Member Modal */}
      <Modal
        isOpen={isAddModalOpen}
        onClose={() => {
          setIsAddModalOpen(false);
          setCreateErrors({ name: "", email: "", password: "" });
        }}
        title="Create Member"
      >
        <form noValidate onSubmit={handleCreateSubmit} className="space-y-4">
          {Object.values(createErrors).some(Boolean) && (
            <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
              Please complete the required fields below.
            </div>
          )}
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Name <span className="text-red-500">*</span></label>
            <input
              type="text"
              required
              aria-required="true"
              aria-invalid={Boolean(createErrors.name)}
              aria-describedby={createErrors.name ? "create-member-name-error" : undefined}
              placeholder="Full Name"
              className={`w-full h-12 px-4 border rounded-xl text-sm text-slate-900 focus:ring-2 outline-none ${createErrors.name ? "border-red-400 focus:border-red-500 focus:ring-red-100" : "border-slate-200 focus:border-[#0055FE] focus:ring-[#0055FE]/10"}`}
              value={formData.name}
              onChange={e => {
                setFormData({ ...formData, name: e.target.value });
                clearCreateError("name");
              }}
            />
            {createErrors.name && <p id="create-member-name-error" className="mt-1 text-xs text-red-600">{createErrors.name}</p>}
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Email <span className="text-red-500">*</span></label>
            <input
              type="email"
              required
              aria-required="true"
              aria-invalid={Boolean(createErrors.email)}
              aria-describedby={createErrors.email ? "create-member-email-error" : undefined}
              placeholder="user@restaurant.com"
              className={`w-full h-12 px-4 border rounded-xl text-sm text-slate-900 focus:ring-2 outline-none ${createErrors.email ? "border-red-400 focus:border-red-500 focus:ring-red-100" : "border-slate-200 focus:border-[#0055FE] focus:ring-[#0055FE]/10"}`}
              value={formData.email}
              onChange={e => {
                setFormData({ ...formData, email: e.target.value });
                clearCreateError("email");
              }}
            />
            {createErrors.email && <p id="create-member-email-error" className="mt-1 text-xs text-red-600">{createErrors.email}</p>}
          </div>
          {/* Username field removed as per request - Email used as username */}
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Password <span className="text-red-500">*</span></label>
            <input
              type="password"
              required
              aria-required="true"
              aria-invalid={Boolean(createErrors.password)}
              aria-describedby={createErrors.password ? "create-member-password-error" : undefined}
              placeholder="••••••••"
              className={`w-full h-12 px-4 border rounded-xl text-sm text-slate-900 focus:ring-2 outline-none ${createErrors.password ? "border-red-400 focus:border-red-500 focus:ring-red-100" : "border-slate-200 focus:border-[#0055FE] focus:ring-[#0055FE]/10"}`}
              value={formData.password}
              onChange={e => {
                setFormData({ ...formData, password: e.target.value });
                clearCreateError("password");
              }}
            />
            {createErrors.password && <p id="create-member-password-error" className="mt-1 text-xs text-red-600">{createErrors.password}</p>}
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Role</label>
            <select
              className="w-full h-12 px-4 border border-slate-200 rounded-xl text-sm text-slate-900 focus:border-[#0055FE] focus:ring-2 focus:ring-[#0055FE]/10 outline-none bg-white"
              value={formData.role}
              onChange={e => setFormData({ ...formData, role: e.target.value })}
            >
              <option value="staff">Staff</option>
              <option value="chef">Chef</option>
              <option value="manager">Manager</option>
              <option value="cashier">Cashier</option>
              {hasBar && <option value="bartender">Bartender</option>}
            </select>
          </div>
          {formData.role === "cashier" && <label className="block text-sm font-medium">
            Till passcode <span className="text-red-500">*</span>
            <input type="password" inputMode="numeric" maxLength={10} placeholder="6 to 10 numbers" autoComplete="new-password"
              className="mt-1 h-12 w-full rounded-xl border border-slate-200 px-4"
              value={formData.passcode} onChange={e => setFormData({ ...formData, passcode: e.target.value })} />
          </label>}
          <button
            type="submit"
            data-testid="submit-btn"
            disabled={loading || (formData.role === "cashier" && !/^[0-9]{6,10}$/.test(formData.passcode))}
            className="w-full h-12 mt-2 bg-[#0055FE] hover:bg-[#0047D1] text-white font-medium rounded-xl transition-colors shadow-lg shadow-blue-500/20 disabled:opacity-70 flex items-center justify-center"
          >
            {loading ? "Creating..." : "Create Member"}
          </button>
        </form>
      </Modal>

      {/* Edit Member Modal */}
      <Modal isOpen={isEditModalOpen} onClose={() => setIsEditModalOpen(false)} title="Edit Member">
        <div className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Name</label>
            <input
              type="text"
              className="w-full h-12 px-4 border border-slate-200 rounded-xl text-sm text-slate-900 focus:border-[#0055FE] focus:ring-2 focus:ring-[#0055FE]/10 outline-none"
              value={formData.name}
              onChange={e => setFormData({ ...formData, name: e.target.value })}
            />
          </div>
          {/* Username field removed */}
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Role</label>
            <select
              className="w-full h-12 px-4 border border-slate-200 rounded-xl text-sm text-slate-900 focus:border-[#0055FE] focus:ring-2 focus:ring-[#0055FE]/10 outline-none bg-white"
              value={formData.role}
              onChange={e => setFormData({ ...formData, role: e.target.value })}
            >
              <option value="staff">Staff</option>
              <option value="chef">Chef</option>
              <option value="manager">Manager</option>
              <option value="cashier">Cashier</option>
              {hasBar && <option value="bartender">Bartender</option>}
            </select>
          </div>
          {formData.role === "cashier" && <label className="block text-sm font-medium">
            Till passcode
            <input type="password" inputMode="numeric" maxLength={10} placeholder="6 to 10 numbers" autoComplete="new-password"
              className="mt-1 h-12 w-full rounded-xl border border-slate-200 px-4"
              value={formData.passcode} onChange={e => setFormData({ ...formData, passcode: e.target.value })} />
          </label>}
          <button
            data-testid="submit-btn"
            onClick={handleEditSubmit}
            disabled={loading}
            className="w-full h-12 mt-2 bg-[#0055FE] hover:bg-[#0047D1] text-white font-medium rounded-xl transition-colors shadow-lg shadow-blue-500/20 disabled:opacity-70 flex items-center justify-center"
          >
            {loading ? "Saving..." : "Save Changes"}
          </button>
        </div>
      </Modal>

      {/* Change Password Modal */}
      <Modal isOpen={isPasswordModalOpen} onClose={() => setIsPasswordModalOpen(false)} title="Change Password">
        <div className="space-y-4">
          <p className="text-sm text-slate-600">Change password for <span className="font-bold text-slate-900">{selectedMember?.first_name}</span></p>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Old Password <span className="text-red-500">*</span></label>
            <input
              type="password"
              required
              aria-required="true"
              aria-invalid={Boolean(passwordErrors.oldPassword)}
              className="w-full h-10 px-3 border border-slate-200 rounded-lg text-sm text-slate-900 focus:border-[#0055FE] focus:ring-2 focus:ring-[#0055FE]/10 outline-none"
              value={passwordData.oldPassword}
              onChange={e => {
                setPasswordData({ ...passwordData, oldPassword: e.target.value });
                setPasswordErrors(current => ({ ...current, oldPassword: "" }));
              }}
            />
            {passwordErrors.oldPassword && <p className="mt-1 text-xs text-red-600" role="alert">{passwordErrors.oldPassword}</p>}
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">New Password <span className="text-red-500">*</span></label>
            <input
              type="password"
              required
              aria-required="true"
              aria-invalid={Boolean(passwordErrors.newPassword)}
              className="w-full h-10 px-3 border border-slate-200 rounded-lg text-sm text-slate-900 focus:border-[#0055FE] focus:ring-2 focus:ring-[#0055FE]/10 outline-none"
              value={passwordData.newPassword}
              onChange={e => {
                setPasswordData({ ...passwordData, newPassword: e.target.value });
                setPasswordErrors(current => ({ ...current, newPassword: "", confirmPassword: "" }));
              }}
            />
            {passwordErrors.newPassword && <p className="mt-1 text-xs text-red-600" role="alert">{passwordErrors.newPassword}</p>}
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Confirm Password <span className="text-red-500">*</span></label>
            <input
              type="password"
              required
              aria-required="true"
              aria-invalid={Boolean(passwordErrors.confirmPassword)}
              className="w-full h-10 px-3 border border-slate-200 rounded-lg text-sm text-slate-900 focus:border-[#0055FE] focus:ring-2 focus:ring-[#0055FE]/10 outline-none"
              value={passwordData.confirmPassword}
              onChange={e => {
                setPasswordData({ ...passwordData, confirmPassword: e.target.value });
                setPasswordErrors(current => ({ ...current, confirmPassword: "" }));
              }}
            />
            {passwordErrors.confirmPassword && <p className="mt-1 text-xs text-red-600" role="alert">{passwordErrors.confirmPassword}</p>}
          </div>
          <button
            onClick={handlePasswordSubmit}
            disabled={loading}
            className="w-full h-10 mt-2 bg-[#0055FE] hover:bg-[#0047D1] text-white font-medium rounded-lg transition-colors shadow-lg shadow-blue-500/20 disabled:opacity-70 flex items-center justify-center"
          >
            {loading ? "Changing..." : "Change Password"}
          </button>
        </div>
      </Modal>

      {/* Delete Modal */}
      <Modal isOpen={isDeleteModalOpen} onClose={() => setIsDeleteModalOpen(false)} title="Delete Member" maxWidth="max-w-sm">
        <div className="space-y-6">
          <p className="text-slate-600">Are you sure you want to delete <span className="font-bold text-slate-900">{selectedMember?.first_name}</span>? This action cannot be undone.</p>
          <div className="flex gap-3">
            <button
              onClick={() => setIsDeleteModalOpen(false)}
              className="flex-1 h-10 border border-slate-200 text-slate-600 font-medium rounded-lg hover:bg-slate-50 transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={handleDeleteSubmit}
              disabled={loading}
              className="flex-1 h-10 bg-red-600 hover:bg-red-700 text-white font-medium rounded-lg transition-colors shadow-lg shadow-red-500/20 disabled:opacity-70 flex items-center justify-center"
            >
              {loading ? "Deleting..." : "Delete Member"}
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
};

export default ScreenRestaurantManagement;
