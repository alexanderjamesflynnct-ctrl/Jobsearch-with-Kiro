// X-axis label selection for the per-day chart. Pure function so it can be unit-tested with node.
// The chart has weekday bars only (Mon-Fri). Every label is the bar of a Monday, i.e. the Monday that starts that week.
// If the window starts mid-week, the first label is the first Monday inside the window.
// When labels would overlap (spacing < minGap, in the same units as plotW), every 2nd/4th/8th... Monday is kept,
// always starting from the first Monday, so every label shown is still a Monday.

const isMonday = (iso) => {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d)).getUTCDay() === 1;
};

export function mondayTickIndices(dates, plotW, minGap = 46) {
  const bw = plotW / Math.max(1, dates.length);
  const mondays = [];
  dates.forEach((iso, i) => { if (isMonday(iso)) mondays.push(i); });
  if (mondays.length < 2) return mondays;
  const spacing = (mondays[1] - mondays[0]) * bw;
  let step = 1;
  while (step * spacing < minGap) step *= 2;
  return mondays.filter((_, k) => k % step === 0);
}
