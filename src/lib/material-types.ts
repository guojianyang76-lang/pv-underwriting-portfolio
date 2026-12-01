export interface MaterialCatalogItem {
  id: string;
  name: string;
  required: boolean;
  min_count: number;
  capture: string;
  checks: { id: string; name: string; phase: number }[];
}
