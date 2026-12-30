export type FoodItem = {
  id: number;
  image1: string;
  image?: string;
  video?: string | null;
  item_name: string; // Updated from 'name' to match typical backend usage, or keep name if frontend uses that. 
  // Checking usage in context: context uses 'name', but API returns 'item_name'. 
  // Context mapping: name: item.item_name. So 'name' is correct for Frontend type.
  name: string;
  category: string;
  category_id?: number | string | null;
  category_name?: string;
  menu_section?: "menu" | "bar";
  station_id?: "kitchen" | "bar";
  is_alcoholic?: boolean;
  double_upgrade_price?: string | number;
  sold_out_today?: boolean;
  sub_category?: number | string | null;
  sub_category_id?: number | string | null;
  sub_category_name?: string;
  price: number;
  available: boolean;
  availability?: boolean;
  description?: string;
  discount_percentage?: number | string;
};
export type ReservationItem = {
  id: number;
  reservationId: string;
  customerName: string;
  tableNo: string;
  guestNo: number;
  cellNumber: string;
  email: string;
  reservationTime: string;
  customRequest: string;
};
export type StaffItem = {
  staffId: number;
  name: string;
  role: string;
  email: string | null;
  password: string | null;
  action: "Active" | "Hold";
};

export type Member = {
  id: number;
  email: string;
  username: string;
  first_name?: string;
  last_name?: string;
  role: string;
  action: string;
  generate: string;
  created_at: string;
  updated_time: string;
  restaurant: string;
  image: string | null;
};

export interface DeviceItem {
  id: number;
  table_name: string;
  region?: string;
  table_number?: string;
  table_url?: string;
  restaurant: number;
  action: string;
  restaurant_name: string;
  username: string;
  user_id?: number;
}

export type ReviewItem = {
  name: string;
  created_time: string;
  guest_no: string | number;
  device_table: string;
  order_id: number;
  rating: number;
};

export type ChatRoomItem = {
  id: string;
  table_name: string;
  time: string;
  user_id: number;
};

export type OrderItem = {
  id: number;
  userName: string;
  guestNo: number;
  tableNo: string;
  orderedItems: number;
  timeOfOrder: string;
  orderId: string;
  status: "Pending" | "Completed" | "Served" | "Cancelled" | "Preparing";
};

export type AssistantCredentials = {
  TwilioNumber: string;
  TwilioSID: string;
  TwilioToken: string;
};
