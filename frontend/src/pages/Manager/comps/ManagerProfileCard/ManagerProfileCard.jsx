import { UserAvatar } from "../../../../components/UserAvatar";
import "./ManagerProfileCard.css";

export function ManagerProfileCard({ profile, loading, showScope = true }) {
  if (loading) {
    return (
      <div className="manager-profile-card manager-profile-card--message" role="status">
        Loading manager profile…
      </div>
    );
  }

  if (!profile) {
    return <div className="manager-profile-card manager-profile-card--message">Manager profile unavailable</div>;
  }

  const { name, email, mobile, designation, current_address, scope, assigned_scopes, photo_url } = profile;
  const normalizedAssignedScopes = Array.isArray(assigned_scopes)
    ? assigned_scopes
        .map((s) => ({
          emp_type: (s?.emp_type || "").trim(),
          circle: (s?.circle || "").trim(),
        }))
        .filter((s) => s.emp_type || s.circle)
    : [];
  const fallbackScope = [scope?.emp_type, scope?.circle].filter(Boolean).join(" · ");
  const scopeLabels = normalizedAssignedScopes.length
    ? normalizedAssignedScopes.map((s) => [s.emp_type, s.circle].filter(Boolean).join(" · "))
    : [fallbackScope || "—"];
  return (
    <div className="manager-profile-card">
      <div className="manager-profile-card__identity">
        <UserAvatar
          user={profile}
          photo_url={photo_url}
          name={name}
          className="manager-profile-card__photo"
          alt={name || "Manager"}
          initialsBg="#155e63"
        />
        <div>
          <h2>{name || "Manager"}</h2>
          {designation && <p>{designation}</p>}
        </div>
      </div>
      {(email || mobile || current_address) && (
        <dl className="manager-profile-card__details">
          {email && <div><dt>Email</dt><dd>{email}</dd></div>}
          {mobile && <div><dt>Phone</dt><dd>{mobile}</dd></div>}
          {current_address && <div><dt>Current address</dt><dd>{current_address}</dd></div>}
        </dl>
      )}
      {showScope && (
        <div className="manager-profile-card__scope">
          <span>Data visible for</span>
          <ul>{Array.from(new Set(scopeLabels)).map((label) => <li key={label}>{label}</li>)}</ul>
        </div>
      )}
    </div>
  );
}
