import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "react-toastify";
import { useUser } from "../../../components/layout/UserContext";
import { postLoginHomePath, setPlanContext, userFromAccessToken } from "../../../utils/planFeatures";
import { persistSessionTimeoutMinutes, SESSION_ENDED_KEY, TENANT_SUSPENDED_CODE } from "../../../utils/sessionTimeout";
import { markSignedIn, setAccessToken } from "../../../utils/authSession";
import "../styles/SignInModal.css";

export const SignInModal = ({ open, onClose, initialError = "" }) => {
  const navigate = useNavigate();
  const { refreshUserData, setSignedInUser } = useUser();

  const [identifier, setIdentifier] = useState("");
  const [otp, setOtp] = useState("");
  const [step, setStep] = useState("identifier");
  const [selectionToken, setSelectionToken] = useState("");
  const [tenantChoices, setTenantChoices] = useState([]);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const overlayRef = useRef(null);

  useEffect(() => {
    if (!open) return;
    setError(initialError || "");
  }, [open, initialError]);

  useEffect(() => {
    if (!open) return undefined;

    const overlay = overlayRef.current;
    const viewport = window.visualViewport;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const syncOverlayToViewport = () => {
      if (!overlay) return;
      const top = viewport?.offsetTop ?? 0;
      const left = viewport?.offsetLeft ?? 0;
      const width = viewport?.width ?? window.innerWidth;
      const height = viewport?.height ?? window.innerHeight;
      overlay.style.top = `${top}px`;
      overlay.style.left = `${left}px`;
      overlay.style.width = `${width}px`;
      overlay.style.height = `${height}px`;
      overlay.style.right = "auto";
      overlay.style.bottom = "auto";
      overlay.classList.toggle("lp-signin-overlay--keyboard", height < window.innerHeight - 80);
    };

    syncOverlayToViewport();
    viewport?.addEventListener("resize", syncOverlayToViewport);
    viewport?.addEventListener("scroll", syncOverlayToViewport);
    window.addEventListener("resize", syncOverlayToViewport);
    window.addEventListener("orientationchange", syncOverlayToViewport);

    return () => {
      document.body.style.overflow = previousOverflow;
      viewport?.removeEventListener("resize", syncOverlayToViewport);
      viewport?.removeEventListener("scroll", syncOverlayToViewport);
      window.removeEventListener("resize", syncOverlayToViewport);
      window.removeEventListener("orientationchange", syncOverlayToViewport);
    };
  }, [open]);

  const resetForm = () => {
    setStep("identifier");
    setOtp("");
    setSelectionToken("");
    setTenantChoices([]);
    setError("");
    setInfo("");
  };

  const handleClose = () => {
    resetForm();
    onClose?.();
  };

  useEffect(() => {
    if (!open) return;
    const onKey = (e) => {
      if (e.key === "Escape") handleClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- close only while open
  }, [open]);

  const handleChangeIdentifier = () => {
    resetForm();
  };

  const handleRequestOtp = async () => {
    if (isSubmitting) return;
    const value = identifier.replace(/\s+/g, "").trim();
    if (!value) {
      setError("Please enter your email.");
      return;
    }
    setIsSubmitting(true);
    setError("");
    setInfo("");

    try {
      const res = await fetch("/api/auth/request-otp", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ identifier: value }),
      });
      const data = await res.json().catch(() => ({}));

      if (data.success) {
        setStep("otp");
        setOtp("");
        setInfo(data.message || "OTP sent. Please check your email.");
        toast.success(data.message || "OTP sent");
        return;
      }

      setError(data.message || "Unable to send OTP. Please try again.");
    } catch (err) {
      console.error(err);
      setError("Unable to send OTP. Please try again.");
    } finally {
      setIsSubmitting(false);
    }
  };

  const completeLogin = async (data) => {
    if (!data?.success) {
      setError("Login succeeded but the session was not established. Try again.");
      return;
    }
    localStorage.removeItem(SESSION_ENDED_KEY);
    if (data.token) setAccessToken(data.token);
    markSignedIn();
    localStorage.setItem("lastActivityAt", String(Date.now()));
    persistSessionTimeoutMinutes(data.session_timeout_minutes);
    setPlanContext(data.plan, data.features);
    toast.success("Login successful!");
    setError("");
    const fromTok = userFromAccessToken(data.token);
    const landingUser = {
      ...data.user,
      emp_type: data.user?.emp_type || data.emp_type || fromTok.emp_type,
      tenant_id: data.user?.tenant_id || data.tenant_id || fromTok.tenant_id,
      is_platform_super_admin: data.user?.is_platform_super_admin ?? data.is_platform_super_admin,
    };
    setSignedInUser(landingUser);
    navigate(postLoginHomePath(landingUser), { replace: true });
    void refreshUserData({ force: true });
  };

  const handleVerifyOtp = async () => {
    if (isSubmitting) return;
    const value = identifier.replace(/\s+/g, "").trim();
    const code = otp.trim();
    if (!value || !code) {
      setError("Please enter the OTP sent to you.");
      return;
    }
    setIsSubmitting(true);
    setError("");

    try {
      const res = await fetch("/api/auth/verify-otp", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ identifier: value, otp: code }),
      });
      const data = await res.json().catch(() => ({}));

      if (data.success && data.requires_tenant_selection) {
        setSelectionToken(data.selection_token || "");
        setTenantChoices(data.tenants || []);
        setInfo(data.message || "Select the company you want to sign in to.");
        setStep("tenant");
        return;
      }

      if (res.ok && data.success) {
        await completeLogin({
          ...data,
          token: data.token || data.access_token,
        });
        return;
      }

      setError(data.message || "Invalid OTP. Please try again.");
    } catch (err) {
      console.error(err);
      setError("Unable to verify OTP. Please try again.");
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleSelectTenant = async (tenantId) => {
    if (isSubmitting) return;
    setIsSubmitting(true);
    setError("");

    try {
      const res = await fetch("/api/auth/select-tenant", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ selection_token: selectionToken, tenant_id: tenantId }),
      });
      const data = await res.json().catch(() => ({}));

      if (data.success && !data.requires_tenant_selection) {
        await completeLogin(data);
        return;
      }

      if (res.status === 401) {
        handleChangeIdentifier();
      }
      setError(data.message || "Unable to sign in to this company. Please try again.");
    } catch (err) {
      console.error(err);
      setError("Unable to sign in to this company. Please try again.");
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleEnterPress = (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    if (step === "tenant") return;
    if (step === "otp") {
      handleVerifyOtp();
    } else {
      handleRequestOtp();
    }
  };

  if (!open) return null;

  return (
    <div
      ref={overlayRef}
      className="lp-signin-overlay"
      role="dialog"
      aria-modal="true"
      aria-labelledby="lp-signin-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) handleClose();
      }}
    >
      <div className="lp-signin-modal">
        <button type="button" className="lp-signin-close" onClick={handleClose} aria-label="Close sign in">
          ×
        </button>

        <div className="lp-signin-head">
          <p className="lp-signin-kicker">SaffoPeople</p>
          <h2 id="lp-signin-title">Sign in</h2>
          <p className="lp-signin-hint">
            {step === "identifier"
              ? "Enter your work email and we’ll send a one-time OTP."
              : step === "otp"
                ? info || "Enter the OTP sent to your email."
                : info || "Select the company you want to open."}
          </p>
        </div>

        {step === "identifier" ? (
          <div className="lp-signin-body">
            <label className="lp-signin-field">
              <span>Email</span>
              <input
                type="email"
                inputMode="email"
                autoComplete="email"
                placeholder="Enter your work email"
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                onKeyDown={handleEnterPress}
                autoFocus
              />
            </label>
            {error && <p className="lp-signin-error">{error}</p>}
            <button className="lp-signin-submit" onClick={handleRequestOtp} disabled={isSubmitting}>
              {isSubmitting ? "Sending OTP..." : "Send OTP"}
            </button>
          </div>
        ) : step === "otp" ? (
          <div className="lp-signin-body">
            <label className="lp-signin-field">
              <span>One-time password</span>
              <input
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                placeholder="Enter OTP"
                value={otp}
                maxLength={8}
                onChange={(e) => setOtp(e.target.value.replace(/\D/g, ""))}
                onKeyDown={handleEnterPress}
                autoFocus
              />
            </label>
            {error && <p className="lp-signin-error">{error}</p>}
            <button className="lp-signin-submit" onClick={handleVerifyOtp} disabled={isSubmitting}>
              {isSubmitting ? "Verifying..." : "Verify & continue"}
            </button>
            <div className="lp-signin-actions">
              <button
                type="button"
                className="lp-signin-link-btn"
                onClick={handleChangeIdentifier}
                disabled={isSubmitting}
              >
                Change email
              </button>
              <button
                type="button"
                className="lp-signin-link-btn"
                onClick={handleRequestOtp}
                disabled={isSubmitting}
              >
                Resend OTP
              </button>
            </div>
          </div>
        ) : (
          <div className="lp-signin-body">
            <div className="lp-signin-tenant-list" role="list">
              {tenantChoices.map((t) => (
                <button
                  key={t.tenant_id}
                  type="button"
                  role="listitem"
                  className="lp-signin-tenant-option"
                  onClick={() => handleSelectTenant(t.tenant_id)}
                  disabled={isSubmitting}
                >
                  {t.name}
                </button>
              ))}
            </div>
            {error && <p className="lp-signin-error">{error}</p>}
            <div className="lp-signin-actions">
              <button
                type="button"
                className="lp-signin-link-btn"
                onClick={handleChangeIdentifier}
                disabled={isSubmitting}
              >
                Use a different email
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export const readLandingSessionMessage = () => {
  const wasExpired = localStorage.getItem(SESSION_ENDED_KEY);
  if (wasExpired === "1") {
    localStorage.removeItem(SESSION_ENDED_KEY);
    return "Your session expired. Please login again.";
  }
  if (wasExpired === TENANT_SUSPENDED_CODE) {
    localStorage.removeItem(SESSION_ENDED_KEY);
    return "Your company's account is suspended. Please contact your administrator.";
  }
  return "";
};
