import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "react-toastify";
import { getAccessToken } from "../utils/authSession";
import { notifyInfo } from "../utils/notify";

const TOAST_ID = "live-notifications";
const POLL_MS = 10_000;
const RETRY_MS = 30_000;

export function useLiveNotifications(enabled, accountId) {
  const navigate = useNavigate();

  useEffect(() => {
    if (!enabled) return undefined;
    let windowToken;
    let controller;
    let timer;
    let groupedCount = 0;

    function openInbox() {
      toast.dismiss(TOAST_ID);
      navigate("/notifications?view=unread");
    }

    function stop() {
      controller?.abort();
      controller = null;
      clearTimeout(timer);
      windowToken = null;
      groupedCount = 0;
      toast.dismiss(TOAST_ID);
    }

    async function poll() {
      if (document.visibilityState !== "visible" || controller) return;
      const current = new AbortController();
      controller = current;
      let delay = POLL_MS;
      const timeout = setTimeout(() => current.abort(), 12_000);
      try {
        const token = getAccessToken();
        const headers = { "Content-Type": "application/json" };
        if (token) headers.Authorization = `Bearer ${token}`;
        const response = await fetch("/api/notifications/live", {
          method: "POST", credentials: "include", cache: "no-store", headers, signal: current.signal,
          body: JSON.stringify({ window: windowToken }),
        });
        if (!response.ok) throw new Error("Could not check live notifications");
        const data = await response.json();
        if (current.signal.aborted || document.visibilityState !== "visible") return;
        if (!data.enabled) {
          windowToken = null;
          delay = RETRY_MS;
          return;
        }
        windowToken = data.window;
        if (data.notifications.length === 0) return;

        const updating = toast.isActive(TOAST_ID);
        groupedCount = data.notifications.length + (updating ? groupedCount : 0);
        const latest = data.notifications.at(-1);
        const message = (
          <div>
            <div>{groupedCount === 1 ? latest.title : `${groupedCount} new notifications`}</div>
            <button type="button" className="live-notification-link" onClick={openInbox}>
              View notifications
            </button>
          </div>
        );
        const options = { autoClose: 5000, closeOnClick: false, role: "status" };
        if (updating) toast.update(TOAST_ID, { ...options, render: message });
        else notifyInfo(message, { ...options, toastId: TOAST_ID });
        window.dispatchEvent(new Event("notificationsUpdated"));
      } catch {
        if (controller === current) windowToken = null;
        delay = RETRY_MS;
      } finally {
        clearTimeout(timeout);
        if (controller === current) {
          controller = null;
          if (document.visibilityState === "visible") timer = setTimeout(poll, delay);
        }
      }
    }

    function onVisibility() {
      stop();
      if (document.visibilityState === "visible") void poll();
    }

    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("offline", stop);
    window.addEventListener("online", onVisibility);
    void poll();
    return () => {
      stop();
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("offline", stop);
      window.removeEventListener("online", onVisibility);
    };
  }, [enabled, accountId, navigate]);
}
