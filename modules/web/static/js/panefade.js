// The window's dissolve between sessions where the browser's own is dear. WebKit (Safari, every browser of an iPhone, the phone
// app there) keeps the snapshots of a finished view transition: a dozen of moves between chats left hundreds of MB in the
// page's process, never given back, and iOS takes the largest page out of memory first. There the new chat fades in by an
// ordinary animation of the same length instead.
export const keepsSnapshots = /AppleWebKit\//.test(navigator.userAgent) && !/Chrom(e|ium)\//.test(navigator.userAgent);

// fn() puts the new pane in; a phone moving between the list and a page has nothing to dissolve (main was not on the screen)
export function fadeIn(fn) {
  const app = document.getElementById("app"), screen = app.dataset.view;
  fn();
  if (app.dataset.view !== screen) return;
  const style = getComputedStyle(document.documentElement);
  document.querySelector("main")?.animate([{ opacity: 0.3 }, { opacity: 1 }],
    { duration: parseFloat(style.getPropertyValue("--dur-pane")) || 140, easing: "ease-out" });
}
