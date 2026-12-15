import { describe, expect, test } from "vitest";
import { escapeHtml, html, jsonForScript, raw } from "@/views/html";
import { distance, money, rent } from "@/views/format";

describe("html", () => {
  test("escapes every interpolated value unless it is already html", () => {
    const name = `<script>alert("x")</script> & 'y'`;
    expect(html`<p>${name}</p>`.__html).toBe("<p>&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; &#39;y&#39;</p>");
    expect(html`<p>${raw("<b>ok</b>")}</p>`.__html).toBe("<p><b>ok</b></p>");
    expect(html`<ul>${["a", "<b>"].map((x) => html`<li>${x}</li>`)}</ul>`.__html).toBe("<ul><li>a</li><li>&lt;b&gt;</li></ul>");
    expect(html`${null}${undefined}${false}${0}`.__html).toBe("0");
    expect(escapeHtml("a&b")).toBe("a&amp;b");
  });

  test("json in a script block can never close the tag", () => {
    expect(jsonForScript({ d: "</script><script>x()</script>" }).__html).not.toContain("</script>");
  });
});

describe("format", () => {
  test("money, rent and distance", () => {
    expect(money(145000)).toBe("£1,450");
    expect(money(167307)).toBe("£1,673.07");
    expect(rent(30000, "weekly")).toBe("£300 a week");
    expect(distance(1)).toBe("about 1 mile");
    expect(distance(0.5)).toBe("about 0.5 miles");
  });
});
