/** A text link that is the only way to something (a person's page from their row) is as tall as
 * its words, about 20 pixels. This makes what can be pressed 44 pixels tall, as the rest of the
 * app's controls are, without making the row taller: an empty box reaches 12 pixels above and
 * below the words and lies over the plain text there. The words themselves take their real place,
 * so a name of two lines never lies over what comes after it. Use it only where nothing else
 * that can be pressed is within 12 pixels above or below. */
export const TAP_TARGET = "relative z-[1] inline-block after:absolute after:inset-x-0 after:-inset-y-3 after:content-['']";
