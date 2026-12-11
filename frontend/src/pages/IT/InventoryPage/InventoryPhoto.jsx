import { useState } from "react";
import ClickableImage from "../../../components/ClickableImage";
import { isAlreadySignedFileUrl, normalizeUploadRel, resolveDisplayFileUrl } from "../../../utils/secureFileUrl";

function Photo({ src, className, ...props }) {
  const [replacement, setReplacement] = useState(null);
  const [unavailable, setUnavailable] = useState(false);

  async function handleImageError() {
    const key = normalizeUploadRel(src);
    if (!replacement && isAlreadySignedFileUrl(src) && /^tenants\/\d+\/itam\//.test(key)) {
      const url = await resolveDisplayFileUrl(key);
      if (isAlreadySignedFileUrl(url) && url !== src) {
        setReplacement(url);
        return;
      }
    }
    setUnavailable(true);
  }

  return unavailable ? (
    <span className={className}>Photo unavailable</span>
  ) : (
    <ClickableImage {...props} className={className} src={replacement || src} onError={handleImageError} />
  );
}

export default function InventoryPhoto({ src, ...props }) {
  return src ? <Photo key={src} src={src} {...props} /> : null;
}
