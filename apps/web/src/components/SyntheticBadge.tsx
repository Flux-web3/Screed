/** Shown on every synthetic (fixture) job so test data is never mistaken for a
 *  real listing. Production APIs do not return synthetic jobs at all. */
export function SyntheticBadge() {
  return (
    <span className="badge badge--synthetic" title="Generated test data, not a real job">
      Synthetic test data — not a real job
    </span>
  );
}
