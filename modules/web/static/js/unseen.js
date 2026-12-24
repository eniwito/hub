// A tab nobody sees draws nothing. The one that keeps the hub's stream for the others in the background (tabs.js) used to
// redraw the whole page on every event, for hours: garbage by the gigabyte, collected late in a tab the browser holds back.
// What the hub sent is taken as it comes (S.snap), and one redraw puts it on the page when the tab is seen again. What
// speaks without the page — its title and icon, the notifications — is told of each skipped redraw (skipped).
let owed = null;
const told = [];
export const skipped = (fn) => { told.push(fn); };
// draw() is owed instead of done now; a page that has not drawn its first snapshot yet draws it, and so does one shown in a
// window of its own while its tab is behind (html[data-hub-watched], voice control's little window)
export function unseen(draw) {
  const root = document.documentElement;
  if (!document.hidden || !root.dataset.snap || root.hasAttribute("data-hub-watched")) { owed = null; return false; }
  owed = draw;
  for (const fn of told) fn();
  return true;
}
document.addEventListener("visibilitychange", () => { const draw = owed; if (draw && !document.hidden) { owed = null; draw(); } });
