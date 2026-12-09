import { useRouteError } from "react-router-dom";
import "./AppUpdateBanner.css";

const CHUNK_ERROR = /failed to fetch dynamically imported module|error loading dynamically imported module|importing a module script failed|unable to preload css|loading (?:css )?chunk .* failed|module script.*mime type/i;

export function AppRouteError() {
  const error = useRouteError();
  const chunkFailed = CHUNK_ERROR.test(error?.message || "");
  return (
    <main className="app-route-error">
      <h1>{chunkFailed ? "This page couldn’t load" : "Something went wrong"}</h1>
      <p>{chunkFailed
        ? "The app may have been updated, or the connection was interrupted. Reload to try again."
        : "Reload the app to try again."}</p>
      <button className="app-update-reload" type="button" onClick={() => window.location.reload()}>Reload app</button>
    </main>
  );
}
