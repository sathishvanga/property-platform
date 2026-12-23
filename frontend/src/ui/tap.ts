/** A text link that is the only way to something (a person's page from their row) is as tall as
 * its words, about 20 pixels. This makes the link itself 44 pixels tall, as the rest of the app's
 * controls are, without making the row taller: the extra height is taken back by the margins, and
 * the link sits above the plain text it overlaps so the whole box can be pressed. Use it only
 * where nothing else that can be pressed is within 12 pixels above or below. */
export const TAP_TARGET = "relative z-[1] -my-3 inline-flex min-h-11 items-center";
