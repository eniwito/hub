// The page draws itself again with every core snapshot, and a node drawn anew under a still mouse starts its hover
// transition over: a button blinks. A section that stays on the page is built as before, and a node of it built the same
// as the one there stays in its place (Settings → About the hub).
import { lookSig, placeNodes } from "./dom.js";

// gone into child by child. Anything else stays or is replaced whole, for its handlers hold the nodes and the values it
// was built with: what a handler holds and the markup does not show goes into a data- attribute
const INTO = ".about, .sp-group, .sp-fold, .sp-fold-body";
const heading = (n) => n.querySelector(":scope > .sp-gh, :scope > summary .sp-lb")?.textContent ?? "";
// how a node looks, in this look of the page; an open fold is not another look
const sigOf = (n) => lookSig() + (n.matches?.(INTO) ? `${n.localName}.${n.className} ${heading(n)}`
  : (n.outerHTML ?? n.textContent).replaceAll(' open=""', ""));

// a node keeps what it was built as: a theme marks the nodes it shows (masks their icons), so later they differ from a build
function stamp(n) {
  n.__built = sigOf(n);
  if (n.matches?.(INTO)) n.childNodes.forEach(stamp);
  return n;
}
// which controls are locked: a press locks its button on the page, and a theme does not
const locks = (n) => (n.matches?.(INTO) ? "" : [n, ...(n.querySelectorAll?.("button, input") ?? [])].map((x) => +!!x.disabled).join(""));
// built as the one on the page was, with no button locked by a press that the new build has open; or looking as that one
// does now (a press has written its answer into it)
const stands = (was, now, fresh, sig) => now === sig || (was.__built === sig && locks(was) === locks(fresh));

// `was` stays on the page for `fresh`; whether a fold is open is as the new one says (setOpen)
function hold(was, fresh, sig) {
  was.__built = sig;
  if ("open" in fresh) was.open = fresh.open;
  if (was.matches?.(INTO)) keepSame(was, [...fresh.childNodes]);
  return was;
}

// the node to have on the page: the one already there, or the new one
export function keepNode(was, fresh) {
  if (!fresh) return fresh;
  const sig = sigOf(fresh);
  return was && stands(was, sigOf(was), fresh, sig) ? hold(was, fresh, sig) : stamp(fresh);
}

// `shown` gets the children of a new build
export function keepSame(shown, built) {
  const old = new Map([...shown.childNodes].map((was) => [was, sigOf(was)]));
  placeNodes(shown, built.map((fresh) => {
    const sig = sigOf(fresh), was = [...old.keys()].find((n) => stands(n, old.get(n), fresh, sig));
    if (!was) return stamp(fresh);
    old.delete(was);
    return hold(was, fresh, sig);
  }));
}
