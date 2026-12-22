// Delivery-company order tags, shared by every screen that lists companies.
// These are the companies we ship with today: the only ones agents can pick.
export const DELIVERY_COMPANIES = ["casa", "mab", "glog", "ibex", "l24", "oscario", "pal", "lx", "k"];

// Replaced companies: meta -> glog, 12livery -> casa, fast (YFD) -> mab.
// Orders shipped before the switch still carry these tags, so they are
// recognized when present but never offered.
export const RETIRED_DELIVERY_COMPANIES = ["meta", "12livery", "fast"];

const ALL_COMPANIES = [...DELIVERY_COMPANIES, ...RETIRED_DELIVERY_COMPANIES];
const lower = (value) => String(value ?? "").trim().toLowerCase();

export const isCompanyTag = (tag) => ALL_COMPANIES.includes(lower(tag));
export const isRetiredCompanyTag = (tag) => RETIRED_DELIVERY_COMPANIES.includes(lower(tag));

// Companies to list in a filter: today's, plus a replaced one only while it
// still appears in the orders being filtered (its returns keep coming in).
export function companiesForFilter(orderTags, selected = "") {
  const present = new Set((orderTags || []).flatMap((tags) => String(tags || "").split(",").map(lower)));
  return ALL_COMPANIES.filter((c) => !isRetiredCompanyTag(c) || present.has(c) || c === lower(selected));
}

// The label popup's picker. The delivery app marks replaced companies hidden;
// one stays listed only for a parcel that is already with it.
export function selectableEnvoyCompanies(companies, currentId = "") {
  return (companies || []).filter((c) => !c?.hidden || String(c.id) === String(currentId));
}
