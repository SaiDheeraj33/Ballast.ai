import { formatDistanceToNowStrict, format } from "date-fns";

/** Compact relative time for dense cards: "35m", "4h", "28d". */
export function agoShort(iso?: string | null) {
  const a = ago(iso);
  if (a === "—") return a;
  return a
    .replace(" ago", "")
    .replace(/^in /, "")
    .replace(/ seconds?/, "s")
    .replace(/ minutes?/, "m")
    .replace(/ hours?/, "h")
    .replace(/ days?/, "d")
    .replace(/ months?/, "mo")
    .replace(/ years?/, "y");
}

export function ago(iso?: string | null) {
  if (!iso) return "—";
  try {
    return formatDistanceToNowStrict(new Date(iso), { addSuffix: true });
  } catch {
    return iso;
  }
}

export function dateTime(iso?: string | null) {
  if (!iso) return "—";
  return format(new Date(iso), "MMM d, HH:mm:ss");
}

export function time(iso?: string | null) {
  if (!iso) return "";
  return format(new Date(iso), "HH:mm:ss.SSS");
}

export function duration(ms?: number | null) {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${ms} ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(1)} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${Math.round(s % 60)}s`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

export function pct(v?: number | null) {
  if (v === null || v === undefined) return "—";
  return `${(v * 100).toFixed(1)}%`;
}

export function shortId(id?: string | null) {
  return id ? id.slice(0, 8) : "—";
}

export function titleCase(s: string) {
  return s.replace(/[_.-]/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}
