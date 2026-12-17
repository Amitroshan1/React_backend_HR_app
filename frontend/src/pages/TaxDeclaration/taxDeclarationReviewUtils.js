import { authHeaders } from "../../utils/sensitiveDataAuth";

export function jsonAuthHeaders() {
    return authHeaders({ "Content-Type": "application/json" });
}

export async function parseApiResponse(res) {
    const text = await res.text();
    if (!text) return { ok: res.ok, data: {} };
    try {
        return { ok: res.ok, data: JSON.parse(text) };
    } catch {
        throw new Error(
            res.status === 404
                ? "Tax declaration API not found. Restart the backend server."
                : res.status === 401 || res.redirected
                    ? "Your session may have expired. Sign in again and retry."
                    : `The tax service returned an unexpected response (HTTP ${res.status}). Retry or contact your administrator.`
        );
    }
}

export { authHeaders };

export function formatAmount(val) {
    const n = Number(val);
    if (!Number.isFinite(n) || n === 0) return "—";
    return `₹${n.toLocaleString("en-IN")}`;
}

export function reviewActionLabel(row) {
    const caps = row.capabilities || {};
    if (caps.can_amend_unlock) return "Amend";
    if (caps.can_verify || caps.can_return_employee || caps.can_resubmit_finance ||
        caps.can_approve || caps.can_return_accounts || caps.can_verify_final_proof ||
        caps.can_return_final_employee || caps.can_resubmit_final_proof ||
        caps.can_approve_final_proof || caps.can_return_final_accounts) return "Review";
    return "View";
}

export function statusBadgeClass(status) {
    const s = (status || "").toLowerCase();
    if (s === "approved") return "tax-decl-status tax-decl-status--approved";
    if (s === "rejected" || s === "returned_to_employee") return "tax-decl-status tax-decl-status--rejected";
    if (s === "submitted" || s === "verified" || s === "returned_to_accounts") return "tax-decl-status tax-decl-status--submitted";
    return "tax-decl-status tax-decl-status--draft";
}

export function itemLabel(schema, sectionCode, itemCode) {
    const sec = (schema?.sections || []).find((s) => s.id === sectionCode);
    const item = (sec?.items || []).find((i) => i.code === itemCode);
    return item?.label || itemCode;
}

export function sectionTitle(schema, sectionCode) {
    const sec = (schema?.sections || []).find((s) => s.id === sectionCode);
    return sec?.title || sectionCode;
}

export function groupItemsBySection(items = []) {
    const groups = [];
    const seen = new Set();
    items.forEach((it) => {
        const code = it.section_code || "OTHER";
        if (!seen.has(code)) {
            seen.add(code);
            groups.push({
                sectionCode: code,
                items: items.filter((row) => (row.section_code || "OTHER") === code),
            });
        }
    });
    return groups;
}

export function docFilePath(doc) {
    if (!doc) return null;
    if (doc.file_path) return doc.file_path;
    const url = doc.url || "";
    const prefix = "/static/uploads/";
    if (url.startsWith(prefix)) return url.slice(prefix.length);
    return null;
}

/** Download a tax declaration supporting document (JWT-protected file route). */
export async function downloadDeclarationDocument(
    doc,
    { apiBase = "/api/accounts", downloadName } = {}
) {
    const path = docFilePath(doc);
    if (!path) throw new Error("File not available");

    const normalized = path.replace(/^\/+/, "").replace(/\\/g, "/");
    const res = await fetch(`${apiBase}/file/${normalized}`, {
        method: "GET",
        headers: authHeaders(),
    });
    if (!res.ok) {
        let msg = "Unable to download file";
        try {
            const j = await res.json();
            msg = j?.message || j?.msg || msg;
        } catch {
            // ignore
        }
        throw new Error(msg);
    }

    const blob = await res.blob();
    const blobUrl = window.URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = blobUrl;
    anchor.download =
        downloadName || doc.original_name || path.split("/").pop() || "document";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => window.URL.revokeObjectURL(blobUrl), 60_000);
}
