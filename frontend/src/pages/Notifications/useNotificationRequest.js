import { useSearchParams } from "react-router-dom";

export function useNotificationRequest() {
  const [params, setParams] = useSearchParams();
  const id = Number(params.get("request"));
  return {
    requestId: Number.isSafeInteger(id) && id > 0 ? id : null,
    clearRequest: () => setParams((previous) => {
      const next = new URLSearchParams(previous);
      next.delete("request");
      return next;
    }, { replace: true }),
  };
}
