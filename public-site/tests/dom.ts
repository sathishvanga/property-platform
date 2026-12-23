/**
 * A small reader for the pages the site itself writes, so tests can ask where on a page a
 * piece of text sits. It knows the markup `views/` produces (closed tags, quoted attributes,
 * `<option>` left open inside a `<datalist>`). Not a general HTML parser.
 */
export type El = { tag: string; attrs: Record<string, string>; classes: string[]; parent: El | null; children: (El | string)[] };

const VOID = new Set(["meta", "link", "input", "img", "br", "hr", "source", "wbr"]);
const TOKEN = /<!--[\s\S]*?-->|<!DOCTYPE[^>]*>|<(\/?)([a-zA-Z][a-zA-Z0-9]*)((?:\s+[^\s"'<>/=]+(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'=<>`]+))?)*)\s*(\/?)>|([^<]+)/g;
const ATTR = /([^\s"'<>/=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;
const ENTITIES: Record<string, string> = { "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'" };

function decode(text: string): string {
  return text.replace(/&(amp|lt|gt|quot|#39);/g, (entity) => ENTITIES[entity] ?? entity);
}

export function parseHtml(html: string): El {
  const root: El = { tag: "#root", attrs: {}, classes: [], parent: null, children: [] };
  let current = root;
  for (const token of html.matchAll(TOKEN)) {
    const [, closing, name, rawAttrs, selfClosing, text] = token;
    if (text !== undefined) {
      current.children.push(decode(text));
      continue;
    }
    if (!name) continue; // a comment or the doctype
    const tag = name.toLowerCase();
    if (closing) {
      // Close up to the nearest open element of this name (an `<option>` may be left open).
      let open: El | null = current;
      while (open && open.tag !== tag) open = open.parent;
      if (open?.parent) current = open.parent;
      continue;
    }
    if (tag === "option" && current.tag === "option" && current.parent) current = current.parent;
    const attrs: Record<string, string> = {};
    for (const [, key, double, single, bare] of (rawAttrs ?? "").matchAll(ATTR)) {
      if (key) attrs[key.toLowerCase()] = decode(double ?? single ?? bare ?? "");
    }
    const el: El = { tag, attrs, classes: (attrs.class ?? "").split(/\s+/).filter(Boolean), parent: current, children: [] };
    current.children.push(el);
    if (!selfClosing && !VOID.has(tag)) current = el;
  }
  return root;
}

/** Every element under `root` (not `root` itself) that passes the test, in page order. */
export function findAll(root: El, test: (el: El) => boolean): El[] {
  const out: El[] = [];
  for (const child of root.children) {
    if (typeof child === "string") continue;
    if (test(child)) out.push(child);
    out.push(...findAll(child, test));
  }
  return out;
}

export function byId(root: El, id: string): El | null {
  return findAll(root, (el) => el.attrs.id === id)[0] ?? null;
}

/** The text of an element and everything inside it, with runs of white space as one space. */
export function textOf(el: El): string {
  const raw = (node: El | string): string => (typeof node === "string" ? node : node.children.map(raw).join(""));
  return raw(el).replace(/\s+/g, " ").trim();
}

/** Every element that directly holds text containing `word`. */
export function holders(root: El, word: string): El[] {
  return [root, ...findAll(root, () => true)].filter((el) => el.children.some((child) => typeof child === "string" && child.includes(word)));
}

/** The element and its ancestors, nearest first, up to but not including the root. */
export function lineage(el: El): El[] {
  const out: El[] = [];
  for (let at: El | null = el; at && at.tag !== "#root"; at = at.parent) out.push(at);
  return out;
}

/** One part of a selector with no combinator: `p`, `.plate`, `a.btn`. Anything else never matches. */
function matchesCompound(el: El, compound: string): boolean {
  const found = /^([a-z][a-z0-9]*)?((?:\.[A-Za-z0-9_-]+)*)$/.exec(compound);
  if (!found || !compound) return false;
  const [, tag, classes] = found;
  if (tag && el.tag !== tag) return false;
  return (classes ?? "")
    .split(".")
    .filter(Boolean)
    .every((name) => el.classes.includes(name));
}

/**
 * Whether the element matches a selector made of tags and classes joined by spaces (any
 * ancestor) or `>` (the parent). A selector with anything else in it (a pseudo-class, an
 * attribute) is taken not to match.
 */
export function matches(el: El, selector: string): boolean {
  const parts = selector.replace(/\s*>\s*/g, " > ").trim().split(/\s+/);
  const last = parts.pop();
  if (!last || !matchesCompound(el, last)) return false;
  let at: El | null = el;
  while (parts.length) {
    const part = parts.pop() as string;
    if (part === ">") {
      const parent = parts.pop();
      at = at?.parent ?? null;
      if (!parent || !at || !matchesCompound(at, parent)) return false;
      continue;
    }
    at = at?.parent ?? null;
    while (at && !matchesCompound(at, part)) at = at.parent;
    if (!at) return false;
  }
  return true;
}
