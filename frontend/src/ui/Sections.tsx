import { useSearchParams } from "react-router-dom";
import { TabLinks } from "./ListNav";

export type Section = { key: string; label: string };

/** A record's page in a few sections, each with its own address (`?section=money`), so a long
 * page is never one long scroll. Returns the open section and the strip of tabs for the header. */
export function useSections(label: string, sections: Section[]) {
  const [params] = useSearchParams();
  const open = sections.find((s) => s.key === params.get("section")) ?? sections[0];
  const to = (key: string) => {
    const next = new URLSearchParams(params);
    if (key === sections[0].key) next.delete("section");
    else next.set("section", key);
    return { search: next.toString() };
  };
  return { section: open.key, tabs: <TabLinks label={label} current={open.key} tabs={sections.map((s) => ({ ...s, to: to(s.key) }))} /> };
}
