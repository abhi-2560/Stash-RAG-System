const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
];

/** "5 minutes ago"; a date once it's more than a week old. */
export function timeAgo(iso: string, now = Date.now()): string {
  const seconds = (now - new Date(iso).getTime()) / 1000;
  if (seconds < 60) return "just now";
  if (seconds > 7 * 86_400) {
    return new Date(iso).toLocaleDateString("en", {
      day: "numeric",
      month: "short",
      year: "numeric",
    });
  }
  const [unit, size] = UNITS.find(([, size]) => seconds >= size)!;
  return new Intl.RelativeTimeFormat("en", { numeric: "auto" }).format(
    -Math.floor(seconds / size),
    unit,
  );
}

/** A URL-friendly name that passes the API's check: lowercase words joined by hyphens. */
export function slugify(name: string): string {
  return name
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .slice(0, 63)
    .replace(/^-+|-+$/g, "");
}

// The server checks these too. Checking here gives an answer before a slow upload.
export const UPLOAD_EXTENSIONS = [".pdf", ".docx", ".html", ".htm", ".md", ".markdown"];
const MAX_UPLOAD_MB = 25;

export function uploadProblem(file: { name: string; size: number }): string | null {
  const name = file.name.toLowerCase();
  if (!UPLOAD_EXTENSIONS.some((extension) => name.endsWith(extension))) {
    return "Only PDF, DOCX, HTML, and Markdown files are supported.";
  }
  if (file.size === 0) return "The file is empty.";
  if (file.size > MAX_UPLOAD_MB * 1024 * 1024)
    return `The file is larger than ${MAX_UPLOAD_MB} MB.`;
  return null;
}

/** count(2, "document") is "2 documents". */
export function count(n: number, noun: string): string {
  return `${n} ${noun}${n === 1 ? "" : "s"}`;
}

const ROLE_NAMES: Record<string, string> = { org_admin: "org admin", org_member: "member" };

type Audited = {
  action: string;
  target: string | null;
  details: Record<string, unknown> | null;
};

/** One audit log entry as a sentence, without who did it or where. */
export function describeAudit({ action, target, details }: Audited): string {
  const d = details ?? {};
  const who = target ?? "someone";
  const role = (value: unknown) => ROLE_NAMES[String(value)] ?? String(value);
  switch (action) {
    case "tenant.create":
      return "Created the organization";
    case "tenant.update": {
      const { name, status } = d as Record<string, { from: string; to: string } | undefined>;
      const parts = [];
      if (name) parts.push(`Renamed the organization from “${name.from}” to “${name.to}”`);
      if (status?.to === "suspended") parts.push("Suspended the organization");
      if (status?.to === "active") parts.push("Made the organization active again");
      return parts.join(". ") || "Changed the organization";
    }
    case "tenant.enter":
      return target ? `Opened the organization’s data (${target})` : "Opened the organization";
    case "invitation.create":
      return `Invited ${target ?? String(d.email ?? "someone")} as ${role(d.persona)}`;
    case "invitation.accept":
      return `Joined by accepting the invitation for ${who}`;
    case "invitation.revoke":
      return `Cancelled the invitation for ${who}`;
    case "user.persona_change":
      return `Changed ${who} from ${role(d.from)} to ${role(d.to)}`;
    case "user.disable":
      return `Disabled ${who}`;
    case "user.enable":
      return `Enabled ${who}`;
    case "document.delete":
      return target ? `Deleted the document “${target}”` : "Deleted a document";
    default:
      return action;
  }
}

/** "$1.25"; small amounts say so instead of rounding to nothing. */
export function usd(amount: number): string {
  if (amount > 0 && amount < 0.01) return "<$0.01";
  return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(amount);
}

export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let size = bytes / 1024;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit++;
  }
  return `${size < 10 ? size.toFixed(1) : Math.round(size)} ${units[unit]}`;
}

/** The last `count` months as "2026-12", newest first, in UTC like the report. */
export function recentMonths(count: number, now = new Date()): string[] {
  return Array.from({ length: count }, (_, ago) =>
    new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - ago, 1)).toISOString().slice(0, 7),
  );
}

export function monthName(month: string): string {
  return new Date(`${month}-01T00:00:00Z`).toLocaleDateString("en", {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });
}
