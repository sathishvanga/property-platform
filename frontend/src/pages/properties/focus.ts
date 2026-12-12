/** Move focus to the page heading once a dialog's trigger has gone away. */
export function focusPageHeading(): void {
  setTimeout(() => {
    const h1 = document.querySelector<HTMLElement>("h1");
    if (!h1) return;
    h1.setAttribute("tabindex", "-1");
    h1.focus();
  }, 0);
}
