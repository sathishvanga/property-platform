import { createContext, useContext } from "react";

/** The place in the fixed header where a page puts its title, main button, tabs and filters.
 * `undefined`: there is no shell around the page (it draws its header itself). `null`: the shell
 * is there but its header is not on the screen yet. */
const HeaderSlotContext = createContext<HTMLElement | null | undefined>(undefined);

export const HeaderSlotProvider = HeaderSlotContext.Provider;
export const useHeaderSlot = () => useContext(HeaderSlotContext);
