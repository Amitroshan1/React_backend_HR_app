import "../../components/Pager.css";

export function RequestHistoryMore({ history }) {
  if (!history.hasMore) return null;

  return (
    <div className="pager">
      {history.error && <span role="alert">Could not load more requests.</span>}
      <div className="pager-controls">
        <button type="button" disabled={history.loadingMore} onClick={history.loadMore}>
          {history.loadingMore ? "Loading…" : history.error ? "Retry" : "Load more"}
        </button>
      </div>
    </div>
  );
}
