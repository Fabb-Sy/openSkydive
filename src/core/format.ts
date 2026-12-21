/** Minutes and seconds, as shown in the pill: 7000 ms is "0:07". */
export function elapsed(ms: number): string {
  const seconds = Math.floor(Math.max(0, ms) / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

/** The quiet detail beside the step title. */
export function stepMeta(step: number, ms: number): string {
  return `step ${step} · ${elapsed(ms)}`;
}
