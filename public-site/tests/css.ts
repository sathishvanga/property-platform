/**
 * A small reader for the site's own stylesheet, so tests can ask "which rule says this?".
 * It knows what `site.css` uses: plain rules, `@media` blocks one level deep, and other
 * at-rules (`@font-face`), which are skipped. Not a general CSS parser.
 */
export type CssRule = { media: string | null; selectors: string[]; declarations: Record<string, string> };

/** The index of the `}` that closes the block opened just before `from`. */
function blockEnd(css: string, from: number): number {
  let depth = 1;
  let quote = "";
  for (let i = from; i < css.length; i += 1) {
    const ch = css[i];
    if (quote) {
      if (ch === quote) quote = "";
    } else if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (ch === "{") {
      depth += 1;
    } else if (ch === "}") {
      depth -= 1;
      if (depth === 0) return i;
    }
  }
  throw new Error("the stylesheet has a block that never closes");
}

/** Split at commas that are not inside brackets: `a, b:is(c, d)` is two selectors. */
function splitSelectors(prelude: string): string[] {
  const out: string[] = [];
  let depth = 0;
  let current = "";
  for (const ch of prelude) {
    if (ch === "(" || ch === "[") depth += 1;
    if (ch === ")" || ch === "]") depth -= 1;
    if (ch === "," && depth === 0) {
      out.push(current);
      current = "";
    } else {
      current += ch;
    }
  }
  out.push(current);
  return out.map((s) => s.trim().replace(/\s+/g, " ")).filter(Boolean);
}

function declarations(block: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const part of block.split(/;(?![^(]*\))/)) {
    const colon = part.indexOf(":");
    if (colon < 0) continue;
    out[part.slice(0, colon).trim()] = part.slice(colon + 1).trim().replace(/\s+/g, " ");
  }
  return out;
}

function parse(css: string, media: string | null, into: CssRule[]): void {
  let at = 0;
  for (;;) {
    const open = css.indexOf("{", at);
    if (open < 0) return;
    const prelude = css.slice(at, open).trim();
    const close = blockEnd(css, open + 1);
    const block = css.slice(open + 1, close);
    if (prelude.startsWith("@media")) {
      parse(block, prelude.slice("@media".length).trim(), into);
    } else if (!prelude.startsWith("@")) {
      into.push({ media, selectors: splitSelectors(prelude), declarations: declarations(block) });
    }
    at = close + 1;
  }
}

/** Every rule of the stylesheet, in order, each with the `@media` condition it sits in. */
export function cssRules(css: string): CssRule[] {
  const rules: CssRule[] = [];
  parse(css.replace(/\/\*[\s\S]*?\*\//g, ""), null, rules);
  return rules;
}

/** The value a selector is given for a property, in the given `@media` block (null: outside any). */
export function declared(rules: readonly CssRule[], selector: string, property: string, media: string | null = null): string | undefined {
  let value: string | undefined;
  for (const rule of rules) {
    if (rule.media === media && rule.selectors.includes(selector) && property in rule.declarations) value = rule.declarations[property];
  }
  return value;
}
