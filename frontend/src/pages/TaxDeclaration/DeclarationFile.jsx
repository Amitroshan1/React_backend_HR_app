import { downloadDeclarationDocument } from "./taxDeclarationReviewUtils";
import { notifyError } from "../../utils/notify";

export default function DeclarationFile({ doc }) {
    const name = doc.original_name || "Download proof";
    if (doc.pending) return <a href={doc.url} download={name}>{name}</a>;
    return (
        <button type="button" className="tax-file-link"
            onClick={() => downloadDeclarationDocument(doc).catch(error => notifyError(error.message))}>
            {name}
        </button>
    );
}
