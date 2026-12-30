import { useQuery } from "@tanstack/react-query";
import axios from "@/lib/axios";
import { useRole } from "@/hooks/useRole";
import type { Licence } from "./common";
export const path = "/owners/group/";
export type Site = Licence & {
  address: string;
  phone: string;
  mode: string;
  state: string;
};
type Group = {
  name: string;
  enabled: boolean;
  color: string;
  tagline: string;
  locations: Site[];
  staff: {
    id: number;
    name: string;
    location: string;
    role: string;
    active: boolean;
  }[];
  activity: {
    created_at: string;
    restaurant__resturent_name: string;
    action: string;
  }[];
};

export function useGroup() {
  const { userInfo } = useRole();
  return useQuery({
    queryKey: ["operations", "group", userInfo?.id],
    enabled: !!userInfo?.id,
    queryFn: async ({ signal }) =>
      (await axios.get<Group>(path, { signal })).data,
    staleTime: 0,
    retry: false,
  });
}
