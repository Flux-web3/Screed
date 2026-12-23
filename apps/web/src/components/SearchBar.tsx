/** Keyword search as a plain GET form: works without JavaScript. */
export function SearchBar({ id, label = "Search jobs" }: { id: string; label?: string }) {
  return (
    <form className="search-bar" method="get" action="/jobs" role="search" aria-label={label}>
      <label htmlFor={id} className="visually-hidden">
        {label}
      </label>
      <input id={id} name="q" type="search" placeholder="Title, skill or company" maxLength={200} />
      <button className="button" type="submit">
        Search
      </button>
    </form>
  );
}
