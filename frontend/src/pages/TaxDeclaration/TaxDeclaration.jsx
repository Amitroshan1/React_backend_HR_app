import DeclarationFile from "./DeclarationFile";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowLeft, ChevronDown, ChevronUp, FileText, Upload } from "lucide-react";
import { useUser } from "../../components/layout/UserContext";
import { useRefreshOnNavigate } from "../../hooks/useRefreshOnNavigate";
import { notifyError, notifyInfo, notifySuccess, notifyWarning } from "../../utils/notify";
import { TaxDeclarationActions } from "./TaxDeclarationActions";
import {
    clampAmountInput,
    docsForItem,
    effectiveDocsForItem,
    FINAL_PROOF_DOC_TYPE,
    formatCapINR,
    formatSectionCapSummary,
    generalDocuments,
    getCapLabel,
    itemEffectiveCap,
    itemKey,
} from "./taxDeclarationCaps";
import {
    defaultFinancialYear,
    financialYearOptions,
    mergeFinancialYears,
} from "../../utils/financialYear";
import "./TaxDeclaration.css";
import { authHeaders } from "../../utils/sensitiveDataAuth";
import { LockSensitiveDataButton } from "../../components/security/SensitiveDataGate";

const AUTH_API = "/api/auth";

const normalizeRegime = (v) => ((v || "").toLowerCase().includes("old") ? "old" : "new");

async function parseApiResponse(res) {
    const text = await res.text();
    if (!text) return { ok: res.ok, data: {} };
    try {
        return { ok: res.ok, data: JSON.parse(text) };
    } catch {
        throw new Error(
            res.status === 404
                ? "Tax declaration API not found. Restart the backend server."
                : "Server returned an invalid response."
        );
    }
}

function schemaItemTypes(schema) {
    const amountKeys = new Set();
    const textKeys = new Set();
    (schema?.sections || []).forEach((sec) => {
        (sec.items || []).forEach((def) => {
            const k = itemKey(sec.id, def.code);
            if (def.type === "amount") amountKeys.add(k);
            else if (def.type === "text") textKeys.add(k);
        });
    });
    return { amountKeys, textKeys };
}

function resolveDeclaredAmount(it) {
    if (it.amount != null && it.amount !== "") return it.amount;
    if (it.amount === 0 || it.amount === "0") return 0;
    return null;
}

function itemsFromDeclaration(declItems = [], schema = null, documents = []) {
    const { amountKeys, textKeys } = schemaItemTypes(schema);
    const map = {};

    declItems.forEach((it) => {
        const k = itemKey(it.section_code, it.item_code);
        if (["IS_METRO", "PARENTS_SENIOR"].includes(it.item_code)) {
            map[k] = {
                section_code: it.section_code,
                item_code: it.item_code,
                type: "boolean",
                value: (it.text_value || "").toLowerCase() === "true",
            };
            return;
        }

        const isAmountLine =
            amountKeys.has(k) ||
            (!schema && it.item_code !== "IS_METRO" && (it.amount != null || it.final_amount != null));

        if (isAmountLine) {
            const declared = resolveDeclaredAmount(it);
            map[k] = {
                section_code: it.section_code,
                item_code: it.item_code,
                type: "amount",
                amount: declared != null ? declared : "",
            };
            return;
        }

        if (textKeys.has(k) || (it.text_value != null && it.text_value !== "")) {
            map[k] = {
                section_code: it.section_code,
                item_code: it.item_code,
                type: "text",
                text_value: it.text_value || "",
            };
        }
    });

    (documents || []).forEach((doc) => {
        if (!doc.section_code || !doc.item_code) return;
        const k = itemKey(doc.section_code, doc.item_code);
        const declItem = declItems.find(
            (it) => itemKey(it.section_code, it.item_code) === k
        );
        const declared = declItem ? resolveDeclaredAmount(declItem) : null;
        if (map[k]) {
            if ((map[k].amount === "" || map[k].amount == null) && declared != null) {
                map[k] = { ...map[k], amount: declared };
            }
            return;
        }
        if (amountKeys.has(k) || declared != null) {
            map[k] = {
                section_code: doc.section_code,
                item_code: doc.item_code,
                type: "amount",
                amount: declared != null ? declared : "",
            };
        }
    });

    return map;
}

function mergeItemsMapWithPersisted(itemsMap, persistedItems = []) {
    const merged = { ...itemsMap };
    persistedItems.forEach((it) => {
        const k = itemKey(it.section_code, it.item_code);
        if (["IS_METRO", "PARENTS_SENIOR"].includes(it.item_code)) {
            if (!merged[k]) {
                merged[k] = {
                    section_code: it.section_code,
                    item_code: it.item_code,
                    type: "boolean",
                    value: (it.text_value || "").toLowerCase() === "true",
                };
            }
            return;
        }
        const declared = resolveDeclaredAmount(it);
        if (declared == null) return;
        const existing = merged[k];
        if (!existing) {
            merged[k] = {
                section_code: it.section_code,
                item_code: it.item_code,
                type: "amount",
                amount: declared,
            };
        }
    });
    return merged;
}

function buildItemsArray(itemsMap, schema, persistedItems = []) {
    const mergedMap = mergeItemsMapWithPersisted(itemsMap, persistedItems);
    const out = [];
    (schema?.sections || []).forEach((sec) => {
        (sec.items || []).forEach((def) => {
            const k = itemKey(sec.id, def.code);
            if (def.readonly && ["OTHER", "OTHER_ELIGIBLE"].includes(def.code)) return;
            const row = mergedMap[k];
            if (!row) return;
            if (def.type === "boolean") {
                out.push({
                    section_code: sec.id,
                    item_code: def.code,
                    type: "boolean",
                    value: Boolean(row.value),
                    text_value: row.value ? "true" : "false",
                });
            } else if (def.type === "text") {
                out.push({
                    section_code: sec.id,
                    item_code: def.code,
                    text_value: row.text_value || "",
                });
            } else {
                out.push({
                    section_code: sec.id,
                    item_code: def.code,
                    amount: row.amount === "" || row.amount == null ? 0 : Number(row.amount),
                });
            }
        });
    });
    return out;
}

function sectionVisible(sec, regime) {
    const when = sec.visible_when?.regime;
    if (!when) return true;
    return when === regime;
}

export const TaxDeclaration = () => {
    const navigate = useNavigate();
    const { userData } = useUser();
    const userId = userData?.user?.id;

    const [loading, setLoading] = useState(true);
    const [saving, setSaving] = useState(false);
    const [schema, setSchema] = useState(null);
    const [, setRules] = useState({ old: {}, new: {} });
    const [employee, setEmployee] = useState(null);
    const [ctc, setCtc] = useState({});
    const [documents, setDocuments] = useState([]);
    const [status, setStatus] = useState("draft");
    const [openSections, setOpenSections] = useState({});
    const statusNotifiedRef = useRef("");

    const [financialYear, setFinancialYear] = useState(defaultFinancialYear);
    const [fyOptions, setFyOptions] = useState(() => financialYearOptions());
    const [taxRegime, setTaxRegime] = useState("new");
    const [itemsMap, setItemsMap] = useState({});
    const [rentCount, setRentCount] = useState(1);
    const [regimeAccepted, setRegimeAccepted] = useState(false);
    const [newRegimeAck, setNewRegimeAck] = useState(false);
    const [finalAccepted, setFinalAccepted] = useState(false);
    const [declarationPlace, setDeclarationPlace] = useState("");
    const [uploadDocType, setUploadDocType] = useState("pan_card");
    const [uploadingKey, setUploadingKey] = useState(null);
    const documentsRef = useRef([]);
    const [declarationPhase, setDeclarationPhase] = useState("provisional");
    const [finalProofStatus, setFinalProofStatus] = useState("");
    const [persistedDeclItems, setPersistedDeclItems] = useState([]);
    const [submissionDeadline, setSubmissionDeadline] = useState(null);

    const regime = normalizeRegime(taxRegime);
    const isLocked = ["submitted", "verified", "returned_to_accounts", "approved"].includes(status);
    const submissionClosed = submissionDeadline && submissionDeadline.is_open === false;
    const hasCtcData = Boolean(
        ctc?.has_ctc
        || Number(ctc?.monthly_gross) > 0
        || Number(ctc?.monthly_basic) > 0
        || Number(ctc?.epf_annual) > 0
    );
    const canSubmitDeclaration = Boolean(
        !saving
        && !isLocked
        && !submissionClosed
        && regimeAccepted
        && (regime !== "new" || newRegimeAck)
        && String(declarationPlace || "").trim()
        && finalAccepted
    );
    const submitDisabledReason = saving
        ? "Saving…"
        : isLocked
            ? "This declaration is already submitted."
            : submissionClosed
                ? `Submission closed on ${submissionDeadline?.deadline_display || "deadline"}`
                : !regimeAccepted
                    ? "Accept the tax regime declaration first."
                    : (regime === "new" && !newRegimeAck)
                        ? "Confirm New Tax Regime selection first."
                        : !String(declarationPlace || "").trim()
                            ? "Enter Place in the employee declaration."
                            : !finalAccepted
                                ? "Accept the final declaration to submit."
                                : "";
    const finalProofEditable =
        status === "approved" &&
        ["", "draft", "rejected"].includes((finalProofStatus || "").toLowerCase());
    const showFinalProofBanner = status === "approved";

    const finalProofBannerMessage = useMemo(() => {
        const fps = (finalProofStatus || "").toLowerCase();
        if (fps === "approved") {
            return "Year-end proof is approved. Open Final proof (top right) to view amounts and documents.";
        }
        if (fps === "submitted") {
            return "Your year-end proof is with Accounts for verification.";
        }
        if (fps === "verified") {
            return "Accounts verified your year-end proof. Finance will approve it next.";
        }
        if (fps === "returned") {
            return "Finance returned the year-end proof to Accounts with remarks.";
        }
        if (fps === "rejected") {
            return "Year-end proof was rejected. Open Final proof (top right) to update amounts and re-upload documents.";
        }
        return "Open Final proof to confirm actual amounts and attach final evidence before payroll closes.";
    }, [finalProofStatus]);

    const loadFinancialYears = useCallback(async () => {
        try {
            const res = await fetch(`${AUTH_API}/tax-declaration/financial-years`, {
                headers: authHeaders(),
            });
            const { ok, data } = await parseApiResponse(res);
            if (ok && data.success && Array.isArray(data.financial_years) && data.financial_years.length) {
                setFyOptions(data.financial_years);
            } else {
                setFyOptions(financialYearOptions());
            }
        } catch {
            setFyOptions(financialYearOptions());
        }
    }, []);

    useEffect(() => {
        loadFinancialYears();
    }, [loadFinancialYears]);

    const sectionCapSummaries = useMemo(() => {
        const out = {};
        (schema?.sections || []).forEach((sec) => {
            const summary = formatSectionCapSummary(sec, itemsMap, ctc);
            if (summary) out[sec.id] = summary;
        });
        return out;
    }, [schema, itemsMap, ctc]);

    const generalDocs = useMemo(() => generalDocuments(documents), [documents]);
    documentsRef.current = documents;

    const revokePendingUrl = (doc) => {
        if (doc?.pending && typeof doc.url === "string" && doc.url.startsWith("blob:")) {
            URL.revokeObjectURL(doc.url);
        }
    };

    const makePendingDoc = (file, extras = {}) => {
        const url = URL.createObjectURL(file);
        return {
            id: `pending-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
            pending: true,
            file,
            url,
            original_name: file.name,
            doc_type: extras.doc_type || uploadDocType,
            section_code: extras.section_code || null,
            item_code: extras.item_code || null,
        };
    };

    const flushPendingDocuments = async () => {
        const pending = (documentsRef.current || []).filter((d) => d.pending && d.file);
        if (!pending.length) return;
        for (const p of pending) {
            const fd = new FormData();
            fd.append("financial_year", financialYear);
            fd.append("doc_type", p.doc_type || "other");
            if (p.section_code) fd.append("section_code", p.section_code);
            if (p.item_code) fd.append("item_code", p.item_code);
            fd.append("file", p.file);
            const res = await fetch(`${AUTH_API}/tax-declaration/self/documents`, {
                method: "POST",
                headers: authHeaders(),
                body: fd,
            });
            const { ok, data } = await parseApiResponse(res);
            if (!ok || !data.success) {
                throw new Error(data.message || `Could not save ${p.original_name || "document"}`);
            }
            revokePendingUrl(p);
        }
    };

    const loadData = useCallback(async (fy) => {
        if (!userId) return;
        setLoading(true);
        try {
            const res = await fetch(
                `${AUTH_API}/tax-declaration/self?financial_year=${encodeURIComponent(fy)}`,
                { headers: authHeaders() }
            );
            const { ok, data } = await parseApiResponse(res);
            if (!ok || !data.success) throw new Error(data.message || "Failed to load");

            if (data.financial_year) {
                setFyOptions((prev) => mergeFinancialYears(prev, [data.financial_year]));
            }

            setSchema(data.schema || {});
            setRules(data.rules || { old: {}, new: {} });
            setEmployee(data.employee || {});
            setCtc(data.ctc || {});
            setSubmissionDeadline(data.submission_deadline || null);
            const decl = data.declaration;
            const declItems = decl?.items || [];
            const declDocs = decl?.documents || [];
            const map = decl
                ? itemsFromDeclaration(declItems, data.schema || {}, declDocs)
                : {};
            if (data.ctc?.epf_annual != null) {
                map[itemKey("80C", "EPF")] = {
                    section_code: "80C",
                    item_code: "EPF",
                    type: "amount",
                    amount: data.ctc.epf_annual,
                    readonly: true,
                };
            }
            setRentCount(Math.max(1, ...declItems.filter(i => i.section_code?.startsWith("HRA_")).map(i => Number(i.section_code.slice(4)) || 1)));
            setItemsMap(map);
            setPersistedDeclItems(declItems);
            setDocuments((prev) => {
                prev.forEach(revokePendingUrl);
                return declDocs;
            });

            if (decl) {
                setStatus(decl.status || "draft");
                setDeclarationPhase(decl.declaration_phase || "provisional");
                setFinalProofStatus(decl.final_proof_status || "");
                setTaxRegime(normalizeRegime(decl.tax_regime) === "old" ? "old" : "new");
                setRegimeAccepted(Boolean(decl.regime_declaration_accepted));
                setNewRegimeAck(Boolean(decl.new_regime_acknowledged));
                setFinalAccepted(Boolean(decl.final_declaration_accepted));
                setDeclarationPlace(decl.declaration_place || "");

                const notifyKey = `${fy}:${decl.status}:${decl.rejection_reason || ""}`;
                if (statusNotifiedRef.current !== notifyKey) {
                    statusNotifiedRef.current = notifyKey;
                    if ((decl.status === "rejected" || decl.status === "returned_to_employee") && decl.rejection_reason) {
                        notifyWarning(`${decl.status === "returned_to_employee" ? "Returned" : "Rejected"}: ${decl.rejection_reason}. Please update and resubmit.`);
                    } else if (decl.status === "submitted") {
                        notifyInfo("Your declaration is with Accounts for verification.");
                    } else if (decl.status === "verified") {
                        notifyInfo("Accounts verified your declaration. Finance will approve it next.");
                    } else if (decl.status === "returned_to_accounts") {
                        notifyInfo("Finance sent remarks to Accounts. Your declaration stays locked until they resubmit.");
                    } else if (decl.status === "approved") {
                        notifyInfo("Your declaration is approved and locked. Contact Finance to amend if needed.");
                    } else if (decl.status === "draft") {
                        const wasAmended = (decl.approval_history || []).some(
                            (h) => (h.action || "").toLowerCase() === "amend_unlock"
                        );
                        if (wasAmended) {
                            notifyInfo("Declaration unlocked for amendment. Update amounts and resubmit.");
                        }
                    }
                }
            } else {
                setStatus("draft");
                setDeclarationPhase("provisional");
                setFinalProofStatus("");
                setPersistedDeclItems([]);
                const profRegime = data.profile?.tax_regime || data.employee?.tax_regime;
                setTaxRegime(normalizeRegime(profRegime) === "old" ? "old" : "new");
                setRegimeAccepted(false);
                setNewRegimeAck(false);
                setFinalAccepted(false);
                setDeclarationPlace("");
            }
        } catch (err) {
            notifyError(err.message || "Unable to load tax declaration");
        } finally {
            setLoading(false);
        }
    }, [userId]);

    useRefreshOnNavigate(() => {
        if (userId) loadData(financialYear);
        else setLoading(false);
    }, [userId, financialYear, loadData]);

    useEffect(() => () => {
        (documentsRef.current || []).forEach(revokePendingUrl);
    }, []);

    const setItem = (section, code, type, value) => {
        const k = itemKey(section, code);
        setItemsMap((prev) => ({
            ...prev,
            [k]: { section_code: section, item_code: code, type, ...value },
        }));
    };

    const toggleSection = (id) => {
        setOpenSections((prev) => ({ ...prev, [id]: !prev[id] }));
    };

    const save = async (submit) => {
        setSaving(true);
        try {
            await flushPendingDocuments();
            const body = {
                financial_year: financialYear,
                tax_regime: taxRegime === "old" ? "Old Tax Regime" : "New Tax Regime",
                items: buildItemsArray(itemsMap, schema, persistedDeclItems),
                regime_declaration_accepted: regimeAccepted,
                new_regime_acknowledged: newRegimeAck,
                final_declaration_accepted: finalAccepted,
                declaration_place: declarationPlace,
                declaration_signed_at: new Date().toISOString().slice(0, 10),
                submit,
            };
            const res = await fetch(`${AUTH_API}/tax-declaration/self`, {
                method: "POST",
                headers: { "Content-Type": "application/json", ...authHeaders() },
                body: JSON.stringify(body),
            });
            const { ok, data } = await parseApiResponse(res);
            if (!ok || !data.success) {
                const msg = data.errors?.length
                    ? data.errors.join(" ")
                    : (data.message || "Save failed");
                throw new Error(msg);
            }
            const savedDecl = data.declaration;
            setStatus(savedDecl?.status || (submit ? "submitted" : "draft"));
            if (data.submission_deadline) {
                setSubmissionDeadline(data.submission_deadline);
            }
            if (savedDecl) {
                const savedItems = savedDecl.items || [];
                setPersistedDeclItems(savedItems);
                setDocuments((prev) => {
                    prev.forEach(revokePendingUrl);
                    return savedDecl.documents || [];
                });
                const refreshedMap = itemsFromDeclaration(
                    savedItems,
                    schema,
                    savedDecl.documents || []
                );
                if (ctc?.epf_annual != null) {
                    refreshedMap[itemKey("80C", "EPF")] = {
                        section_code: "80C",
                        item_code: "EPF",
                        type: "amount",
                        amount: ctc.epf_annual,
                        readonly: true,
                    };
                }
                setItemsMap(refreshedMap);
            }
            notifySuccess(data.message);
        } catch (err) {
            notifyError(err.message || "Unable to save");
        } finally {
            setSaving(false);
        }
    };

    const handleItemUpload = async (e, sec, def) => {
        const file = e.target.files?.[0];
        if (!file) return;
        const key = itemKey(sec.id, def.code);
        setUploadingKey(key);
        try {
            const pending = makePendingDoc(file, {
                doc_type: def.document_type || "other",
                section_code: sec.id,
                item_code: def.code,
            });
            setItemsMap((prev) => {
                const k = itemKey(sec.id, def.code);
                if (prev[k]?.amount != null && prev[k].amount !== "") return prev;
                const declItem = persistedDeclItems.find(
                    (it) => itemKey(it.section_code, it.item_code) === k
                );
                const declared =
                    declItem?.amount != null && declItem.amount !== ""
                        ? declItem.amount
                        : "";
                return {
                    ...prev,
                    [k]: {
                        section_code: sec.id,
                        item_code: def.code,
                        type: "amount",
                        amount: prev[k]?.amount ?? declared,
                    },
                };
            });
            setDocuments((prev) => {
                const filtered = prev.filter((d) => {
                    const sameItem =
                        String(d.section_code || "").toUpperCase() === String(sec.id).toUpperCase()
                        && String(d.item_code || "").toUpperCase() === String(def.code).toUpperCase();
                    if (sameItem && d.pending) revokePendingUrl(d);
                    if ((d.doc_type || "").toLowerCase() === FINAL_PROOF_DOC_TYPE) return true;
                    return !sameItem;
                });
                return [...filtered, pending];
            });
            notifyInfo("File added. Save draft to keep it after you log out.");
        } catch (err) {
            notifyError(err.message || "Upload failed");
        } finally {
            setUploadingKey(null);
            e.target.value = "";
        }
    };

    const handleUpload = async (e) => {
        const file = e.target.files?.[0];
        if (!file) return;
        try {
            const pending = makePendingDoc(file, { doc_type: uploadDocType });
            setDocuments((prev) => [...prev, pending]);
            notifyInfo("File added. Save draft to keep it after you log out.");
        } catch (err) {
            notifyError(err.message || "Upload failed");
        } finally {
            e.target.value = "";
        }
    };

    const removeDoc = async (docId) => {
        const current = (documentsRef.current || []).find((d) => d.id === docId);
        if (current?.pending) {
            revokePendingUrl(current);
            setDocuments((prev) => prev.filter((d) => d.id !== docId));
            return;
        }
        try {
            const res = await fetch(`${AUTH_API}/tax-declaration/self/documents/${docId}`, {
                method: "DELETE",
                headers: authHeaders(),
            });
            const { ok, data } = await parseApiResponse(res);
            if (!ok || !data.success) throw new Error(data.message || "Delete failed");
            setDocuments((prev) => prev.filter((d) => d.id !== docId));
        } catch (err) {
            notifyError(err.message || "Delete failed");
        }
    };

    const renderAmountItemRow = (sec, def) => {
        const k = itemKey(sec.id, def.code);
        const row = itemsMap[k] || {};
        const readonly = isLocked || def.readonly || def.code === "EPF";
        const capLabel = getCapLabel(def, sec, itemsMap, ctc);
        const itemCap = itemEffectiveCap(def, sec, itemsMap, ctc);
        const { docs: itemDocs, isYearEnd: isYearEndProof } = effectiveDocsForItem(
            documents,
            sec.id,
            def.code
        );
        const isUploading = uploadingKey === k;
        const overCap = itemCap != null && Number(row.amount || 0) > itemCap;

        return (
            <div key={k} className={`tax-decl-item-row${overCap ? " tax-decl-item-row--over" : ""}`}>
                <div className="tax-decl-item-row__label">
                    <strong>{def.label}</strong>
                    {capLabel && <span className="tax-decl-item-row__cap">{capLabel}</span>}
                </div>
                <div className="tax-decl-item-row__amount">
                    <input
                        type="number"
                        min="0"
                        max={itemCap != null ? itemCap : undefined}
                        step="1"
                        className="tax-decl-control"
                        disabled={readonly}
                        value={def.code === "EMPLOYER_NPS" ? ctc.nps_annual ?? 0 : row.amount ?? ""}
                        onChange={(e) => {
                            const val = clampAmountInput(e.target.value, itemCap);
                            setItem(sec.id, def.code, "amount", { amount: val });
                        }}
                        placeholder="0"
                        title={
                            itemCap != null
                                ? `Maximum for this line: ${formatCapINR(itemCap)}`
                                : undefined
                        }
                    />
                </div>
                <div className="tax-decl-item-row__proof">
                    {def.proof_required && (!readonly || itemDocs.length > 0) ? (
                        <>
                            {!readonly && (
                                <label className="tax-decl-item-upload">
                                    <Upload size={14} aria-hidden />
                                    {isUploading ? "Uploading…" : itemDocs.length ? "Replace" : "Upload proof"}
                                    <input
                                        type="file"
                                        hidden
                                        disabled={isUploading}
                                        onChange={(ev) => handleItemUpload(ev, sec, def)}
                                    />
                                </label>
                            )}
                            {itemDocs.length > 0 ? (
                                itemDocs.map((doc) => (
                                    <div key={doc.id} className="tax-decl-item-doc">
                                        <DeclarationFile key={doc.id} doc={doc} />
                                        {isYearEndProof && (
                                            <small className="tax-decl-proof-updated-note">
                                                Updated — year-end proof
                                            </small>
                                        )}
                                        {!isLocked && !isYearEndProof && (
                                            <button type="button" onClick={() => removeDoc(doc.id)}>×</button>
                                        )}
                                        {!isLocked && isYearEndProof && (
                                            <span className="tax-decl-muted tax-decl-proof-updated-hint">
                                                Manage on Final proof page
                                            </span>
                                        )}
                                    </div>
                                ))
                            ) : (
                                !readonly && <span className="tax-decl-muted">No file yet</span>
                            )}
                        </>
                    ) : (
                        <span className="tax-decl-muted">—</span>
                    )}
                </div>
            </div>
        );
    };

    const renderSectionFields = (sec) => {
        const amountItems = (sec.items || []).filter((d) => d.type === "amount");
        const otherItems = (sec.items || []).filter((d) => d.type !== "amount");
        const useItemTable = amountItems.length > 0 && (sec.visible_when?.regime === "old" || sec.id === "PREV_EMPLOYER");
        const capSummary = sectionCapSummaries[sec.id];

        return (
            <>
                {useItemTable && (
                    <div className="tax-decl-item-table">
                        {capSummary && (
                            <div
                                className={`tax-decl-section-remaining${capSummary.remaining === 0 ? " tax-decl-section-remaining--full" : ""}`}
                                role="status"
                            >
                                {capSummary.label}
                            </div>
                        )}
                        <div className="tax-decl-item-table-head">
                            <span>Investment / deduction</span>
                            <span>Amount (₹)</span>
                            <span>Supporting proof</span>
                        </div>
                        {amountItems.map((def) => renderAmountItemRow(sec, def))}
                    </div>
                )}
                <div className={useItemTable ? "tax-decl-form tax-decl-form--after-table" : "tax-decl-form"}>
                    {(useItemTable ? otherItems : sec.items || []).map((def) => renderField(sec, def))}
                </div>
            </>
        );
    };

    const renderField = (sec, def) => {
        const k = itemKey(sec.id, def.code);
        const row = itemsMap[k] || {};
        const readonly = isLocked || def.readonly || def.code === "EPF";

        if (def.type === "boolean") {
            return (
                <label key={k} className="tax-decl-field tax-decl-field--check">
                    <input
                        type="checkbox"
                        className="tax-decl-checkbox"
                        disabled={readonly}
                        checked={Boolean(row.value)}
                        onChange={(e) => setItem(sec.id, def.code, "boolean", { value: e.target.checked })}
                    />
                    <span className="tax-decl-label">{def.label}</span>
                </label>
            );
        }
        if (def.type === "text") {
            return (
                <label key={k} className="tax-decl-field">
                    <span className="tax-decl-label">{def.label}</span>
                    <input
                        type={["RENT_FROM", "RENT_TO"].includes(def.code) ? "month" : "text"}
                        className="tax-decl-control"
                        disabled={readonly}
                        value={row.text_value || ""}
                        onChange={(e) => setItem(sec.id, def.code, "text", { text_value: e.target.value })}
                    />
                </label>
            );
        }
        return (
            <label key={k} className="tax-decl-field">
                <span className="tax-decl-label">{def.label}</span>
                <input
                    type="number"
                    min="0"
                    className="tax-decl-control"
                    disabled={readonly}
                    value={def.code === "EMPLOYER_NPS" ? ctc.nps_annual ?? 0 : row.amount ?? ""}
                    onChange={(e) => setItem(sec.id, def.code, "amount", { amount: e.target.value })}
                />
            </label>
        );
    };

    return (
        <div className="tax-decl-page">
            <button type="button" className="tax-decl-back" onClick={() => navigate("/dashboard")}>
                <ArrowLeft size={18} aria-hidden />
                Back to Dashboard
            </button>

            <div className="sensitive-lock-row">
                <LockSensitiveDataButton />
            </div>

            <div className="tax-decl-card">
                <div className="tax-decl-header">
                    <div className="tax-decl-header-main">
                        <div className="tax-decl-header-icon">
                            <FileText size={22} aria-hidden />
                        </div>
                        <div>
                            <h1>Tax Saving Declaration</h1>
                            <p>
                                FY {financialYear}
                                {status ? ` · ${status.replace(/_/g, " ")}` : ""}
                            </p>
                        </div>
                    </div>
                    <TaxDeclarationActions
                        hasCtcData={hasCtcData}
                        declarationApproved={status === "approved"}
                        finalProofEditable={finalProofEditable}
                        finalProofNeedsAction={finalProofEditable}
                        finalProofStatus={finalProofStatus}
                    />
                </div>

                {submissionDeadline?.notice && (
                    <div
                        className={`tax-decl-deadline-marquee tax-decl-deadline-marquee--${
                            submissionDeadline.is_open ? "open" : "closed"
                        }`}
                        role="status"
                    >
                        <div className="tax-decl-deadline-marquee-track">
                            <span>{submissionDeadline.notice}</span>
                            <span aria-hidden="true">{submissionDeadline.notice}</span>
                        </div>
                    </div>
                )}

                {showFinalProofBanner && (
                    <div
                        className={`tax-decl-banner tax-decl-banner--final-proof${
                            finalProofEditable ? "" : " tax-decl-banner--muted"
                        }`}
                        role="status"
                    >
                        <strong>Year-end final proof</strong>
                        <p className="tax-decl-muted">
                            {finalProofBannerMessage}
                        </p>
                        <p className="tax-decl-muted tax-decl-banner--final-proof-meta">
                            Phase: <strong>{declarationPhase}</strong>
                            {finalProofStatus ? (
                                <>
                                    {" · "}
                                    Status: <strong>{finalProofStatus}</strong>
                                </>
                            ) : null}
                        </p>
                    </div>
                )}

                {loading && <p className="tax-decl-muted">Loading…</p>}

                {!loading && (
                    <>
                        <section className="tax-decl-section">
                            <h2 className="tax-decl-section-title">Employee Information</h2>
                            <div className="tax-decl-info-grid">
                                <div><span>Employee ID</span><strong>{employee?.employee_id || "—"}</strong></div>
                                <div><span>Employee Name</span><strong>{employee?.employee_name || "—"}</strong></div>
                                <div><span>Department</span><strong>{employee?.department || "—"}</strong></div>
                                <div><span>Designation</span><strong>{employee?.designation || "—"}</strong></div>
                                <div><span>PAN</span><strong>{employee?.pan || "—"}</strong></div>
                                <label className="tax-decl-field">
                                    <span className="tax-decl-label">Financial Year</span>
                                    <select
                                        className="tax-decl-control"
                                        disabled={isLocked}
                                        value={financialYear}
                                        onChange={(e) => {
                                            setFinancialYear(e.target.value);
                                            loadData(e.target.value);
                                        }}
                                    >
                                        {fyOptions.map((fy) => (
                                            <option key={fy} value={fy}>{fy}</option>
                                        ))}
                                    </select>
                                </label>
                            </div>
                        </section>

                        <section className="tax-decl-section">
                            {ctc.has_ctc && <aside className="tax-basis" aria-label="Payroll inputs">
                                <strong>{ctc.payroll_basis}</strong>
                                <div>{[["Estimated annual earnings", ctc.gross_annual], ["EPF deducted", ctc.epf_paid],
                                    ["Projected annual EPF", ctc.epf_annual], ["Employer NPS", ctc.nps_annual]].map(([label, amount]) =>
                                    <span key={label}>{label}<b>{amount == null ? "Unavailable" : Number(amount).toLocaleString("en-IN", {style: "currency", currency: "INR"})}</b></span>)}</div>
                                {ctc.missing_months?.length > 0 && <small>Check missing payroll months with Accounts. {ctc.missing_months.join(", ")}</small>}
                            </aside>}
                            <h2 className="tax-decl-section-title">
                                {schema?.regime_section?.title || "Section A: Tax Regime Selection"}
                            </h2>
                            <div className="tax-decl-regime-radios">
                                <label className="tax-decl-radio">
                                    <input
                                        type="radio"
                                        name="tax_regime"
                                        disabled={isLocked}
                                        checked={taxRegime === "old"}
                                        onChange={() => setTaxRegime("old")}
                                    />
                                    Old Tax Regime
                                </label>
                                <label className="tax-decl-radio">
                                    <input
                                        type="radio"
                                        name="tax_regime"
                                        disabled={isLocked}
                                        checked={taxRegime === "new"}
                                        onChange={() => setTaxRegime("new")}
                                    />
                                    New Tax Regime
                                </label>
                            </div>
                            <p className="tax-decl-decl-text">
                                {schema?.regime_section?.declaration_text}
                            </p>
                            <label className="tax-decl-field tax-decl-field--check">
                                <input
                                    type="checkbox"
                                    className="tax-decl-checkbox"
                                    disabled={isLocked}
                                    checked={regimeAccepted}
                                    onChange={(e) => setRegimeAccepted(e.target.checked)}
                                />
                                <span className="tax-decl-label">I accept the tax regime declaration above</span>
                            </label>
                        </section>

                        {regime === "new" && (
                            <section className="tax-decl-section">
                                <h2 className="tax-decl-section-title">
                                    {schema?.new_regime_section?.title || "Section C: New Tax Regime"}
                                </h2>
                                <p className="tax-decl-decl-text">
                                    {schema?.new_regime_section?.acknowledgment_text}
                                </p>
                                <label className="tax-decl-field tax-decl-field--check">
                                    <input
                                        type="checkbox"
                                        className="tax-decl-checkbox"
                                        disabled={isLocked}
                                        checked={newRegimeAck}
                                        onChange={(e) => setNewRegimeAck(e.target.checked)}
                                    />
                                    <span className="tax-decl-label">I confirm New Tax Regime selection</span>
                                </label>
                            </section>
                        )}

                        {(schema?.sections || [])
                            .filter((sec) => sectionVisible(sec, regime) && (!sec.rent_period || sec.rent_period <= rentCount))
                            .map((sec) => (
                                <section key={sec.id} className="tax-decl-section tax-decl-section--collapsible">
                                    <button
                                        type="button"
                                        className="tax-decl-section-toggle"
                                        onClick={() => toggleSection(sec.id)}
                                    >
                                        <span>
                                            {sec.title}
                                            {sectionCapSummaries[sec.id] && (
                                                <small className="tax-decl-cap">
                                                    Remaining {formatCapINR(sectionCapSummaries[sec.id].remaining)}
                                                    {" / "}
                                                    {formatCapINR(sectionCapSummaries[sec.id].cap)}
                                                </small>
                                            )}
                                        </span>
                                        {openSections[sec.id] ? <ChevronUp size={18} /> : <ChevronDown size={18} />}
                                    </button>
                                    {openSections[sec.id] !== false && renderSectionFields(sec)}
                                    {!isLocked && rentCount < 12 && (sec.rent_period || (sec.id === "HRA" ? 1 : 0)) === rentCount &&
                                        <button type="button" className="tax-decl-btn tax-decl-btn--secondary"
                                            onClick={() => { setRentCount(rentCount + 1); setOpenSections(prev => ({...prev, ["HRA_" + (rentCount + 1)]: true})); }}>
                                            Add rent period
                                        </button>}
                                </section>
                            ))}

                        <section className="tax-decl-section">
                            <h2 className="tax-decl-section-title">Section F: General Documents</h2>
                            <p className="tax-decl-muted">Upload PAN and any other general supporting documents (PDF, Word, Excel, images, etc. — max 5 MB)</p>
                            {!isLocked && (
                                <div className="tax-decl-upload-row">
                                    <select
                                        className="tax-decl-control tax-decl-control--compact"
                                        value={uploadDocType}
                                        onChange={(e) => setUploadDocType(e.target.value)}
                                    >
                                        {(schema?.general_document_types || schema?.document_types || []).map((d) => (
                                            <option key={d.code} value={d.code}>{d.label}</option>
                                        ))}
                                    </select>
                                    <label className="tax-decl-upload-btn">
                                        <Upload size={16} />
                                        {uploadingKey === "general" ? "Adding…" : "Choose file"}
                                        <input
                                            type="file"
                                            hidden
                                            onChange={async (e) => {
                                                setUploadingKey("general");
                                                await handleUpload(e);
                                                setUploadingKey(null);
                                            }}
                                        />
                                    </label>
                                </div>
                            )}
                            <ul className="tax-decl-doc-list">
                                {generalDocs.map((doc) => (
                                    <li key={doc.id}>
                                        <DeclarationFile key={doc.id} doc={doc} />
                                        {doc.pending ? (
                                            <small className="tax-decl-muted"> Unsaved — use Save draft</small>
                                        ) : null}
                                        {!isLocked && (
                                            <button type="button" onClick={() => removeDoc(doc.id)}>Remove</button>
                                        )}
                                    </li>
                                ))}
                                {generalDocs.length === 0 && <li className="tax-decl-muted">No general documents uploaded yet.</li>}
                            </ul>
                        </section>

                        <section className="tax-decl-section">
                            <h2 className="tax-decl-section-title">Employee Declaration</h2>
                            <p className="tax-decl-decl-text">{schema?.final_declaration?.text}</p>
                            <label className="tax-decl-field tax-decl-field--place">
                                <span className="tax-decl-label">Place</span>
                                <input
                                    type="text"
                                    className="tax-decl-control"
                                    disabled={isLocked}
                                    value={declarationPlace}
                                    onChange={(e) => setDeclarationPlace(e.target.value)}
                                    placeholder="City / town"
                                />
                            </label>
                            <div className="tax-decl-sign-grid">
                                <div>
                                    <span className="tax-decl-sign-label">Name</span>
                                    <strong>{employee?.employee_name || "—"}</strong>
                                </div>
                                <div>
                                    <span className="tax-decl-sign-label">Employee ID</span>
                                    <strong>{employee?.employee_id || "—"}</strong>
                                </div>
                                <div>
                                    <span className="tax-decl-sign-label">Date</span>
                                    <strong>{new Date().toLocaleDateString("en-IN")}</strong>
                                </div>
                            </div>
                            <label className="tax-decl-field tax-decl-field--check">
                                <input
                                    type="checkbox"
                                    className="tax-decl-checkbox"
                                    disabled={isLocked}
                                    checked={finalAccepted}
                                    onChange={(e) => setFinalAccepted(e.target.checked)}
                                />
                                <span className="tax-decl-label">I accept the final declaration</span>
                            </label>
                        </section>

                        <div className="tax-decl-actions">
                            {!isLocked && (
                                <>
                                    <button
                                        type="button"
                                        className="tax-decl-btn tax-decl-btn--secondary"
                                        disabled={saving}
                                        onClick={() => save(false)}
                                    >
                                        {saving ? "Saving…" : "Save draft"}
                                    </button>
                                    <button
                                        type="button"
                                        className="tax-decl-btn tax-decl-btn--primary"
                                        disabled={!canSubmitDeclaration}
                                        onClick={() => save(true)}
                                        title={submitDisabledReason || undefined}
                                    >
                                        {saving ? "Submitting…" : "Submit declaration"}
                                    </button>
                                </>
                            )}
                        </div>
                    </>
                )}
            </div>
        </div>
    );
};
