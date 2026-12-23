export type Meta = { total?: number; page?: number; pages?: number };

export type ListingStatus =
  | "importing" | "draft" | "publishing" | "active" | "out_of_stock" | "ended" | "error";

export type ListingSummary = {
  id: string; source_id: string; source_url: string; is_demo: boolean; title: string; image: string | null;
  status: ListingStatus; error: string | null; vero_hits: string[]; currency: string; account: string;
  variant_count: number; quantity: number; price_min: number | null; price_max: number | null;
  profit_min: number | null; ebay_item_id: string | null; ebay_url: string | null;
  last_checked_at: string | null; monitor_enabled: boolean;
};

export type Variant = {
  id: string; options: Record<string, string>; image: string | null; enabled: boolean; source_price: number;
  source_stock: number; price: number; quantity: number; price_locked: boolean; profit: number;
};

export type AppEvent = { id: string; kind: string; message: string; listing_id: string | null; created_at: string };

export type ListingDetail = ListingSummary & {
  source_title: string; ebay_title: string; description: string; images: string[];
  aspects: Record<string, string[]>; category_id: string; category_name: string; vero_ack: boolean;
  shipping_cost: number; shipping_service: string; shipping_days: number | null; account_id: string;
  variants: Variant[]; events: AppEvent[];
};

export type Order = {
  id: string; ebay_order_id: string; title: string; options: Record<string, string>; quantity: number;
  sale_total: number; currency: string; status: string; error: string | null; source_order_id: string | null;
  source_cost: number | null; profit: number | null; tracking_number: string | null;
  ship_to: Record<string, string> | null; listing_id: string | null; account: string; source_url: string | null;
  created_at: string;
};

export type EbayAccount = {
  id: string; username: string; mode: "api" | "demo"; marketplace: string; currency: string;
  config: Record<string, string>;
};

export type Connections = {
  demo_mode: boolean; ebay_ready: boolean; ebay_sandbox: boolean; aliexpress_ready: boolean;
  telegram_ready: boolean; marketplaces: string[]; aliexpress: { account: string } | null;
  ebay_accounts: EbayAccount[];
};

export type Tier = { min: number; max: number; profit_percent: number; profit_fixed: number };

export type Prefs = {
  profit_percent: number; profit_fixed: number; fee_percent: number; fee_fixed: number; ad_percent: number;
  price_ending: number | null; price_tiers: Tier[]; quantity: number; min_source_stock: number;
  monitor_minutes: number; blocked_words: string[]; telegram_chat_id: string;
};
