export function LoadMore({ page, showError = true }) {
  return (
    <>
      {showError && page.error && <p role="alert">{page.error}</p>}
      {page.cursor !== null && (
        <button className="manager-load-more" type="button" disabled={page.loadingMore} onClick={page.loadMore}>
          {page.loadingMore ? "Loading…" : "Load 5 more"}
        </button>
      )}
    </>
  );
}
