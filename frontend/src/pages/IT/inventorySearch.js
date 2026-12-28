/** Fields shared by the Inventory searches. Keep in step with it.py `_UNIT_SEARCH`. */
export const INVENTORY_SEARCH_FIELDS = [
  "name",
  "assetName",
  "inventoryCode",
  "inventory_code",
  "hwType",
  "hw_type",
  "category",
  "vendor",
  "location",
  "brand",
  "make",
  "model",
  "projectCode",
  "projectRefCode",
  "unitCode",
  "assetId",
  "laptopCode",
  "serialNumber",
  "serialNo",
  "imei",
  "imei1",
  "imei2",
  "assetTag",
  "deviceType",
  "deviceLocation",
];

export const INVENTORY_SEARCH_PLACEHOLDER = "Search name, project, code, serial, IMEI…";

export function matchesInventorySearch(record, needle, extraFields = []) {
  if (!record) return false;
  const q = String(needle ?? "").trim().toLowerCase();
  if (!q) return true;
  return [...INVENTORY_SEARCH_FIELDS, ...extraFields].some((field) => {
    const value = record[field];
    if (value == null || value === "—" || typeof value === "object") return false;
    return String(value).toLowerCase().includes(q);
  });
}

const indexes = new WeakMap();

function findById(list, id) {
  if (id == null || id === "" || !Array.isArray(list)) return undefined;
  let index = indexes.get(list);
  if (!index || index.size !== list.length) {
    index = new Map(list.map((entry) => [String(entry?.id), entry]));
    indexes.set(list, index);
  }
  return index.get(String(id));
}

/** Matches a status or history row, or the unit and catalog item it links to. */
export function matchesLinkedInventorySearch(record, needle, { units, inventory, extraFields = [] } = {}) {
  if (!record) return false;
  if (matchesInventorySearch(record, needle, extraFields)) return true;
  const software = String(record.category || "").toLowerCase() === "software";
  const unit = software ? undefined : findById(units, record.assetUnitId);
  const item = record.catalog || findById(inventory, record.inventoryId);
  return matchesInventorySearch(unit, needle) || matchesInventorySearch(item, needle);
}
