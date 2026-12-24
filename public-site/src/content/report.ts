import { SITE_NAME } from "./site";

/** The words of the report form and its confirmation. Markup: `views/report.ts`. */
export const REPORT_PAGE = {
  title: "Report this listing",
  back: "Back to the listing",
  lede: `Tell us what is wrong. Your report goes to the ${SITE_NAME} team, who can take a listing down.`,
  what: "The listing you are reporting",
  legend: "What is wrong with it?",
  /** The reasons in the order shown, by the key the API takes, each with a short explanation. */
  reasons: [
    { value: "scam", label: "Suspected scam", hint: "Asks for money before a viewing, or looks fake" },
    { value: "misleading", label: "Misleading information", hint: "Photos, rent or details do not match" },
    { value: "already_let", label: "Already let", hint: "The home is no longer available" },
    { value: "discriminatory", label: "Discriminatory content", hint: "For example \u201cno benefits\u201d" },
    { value: "offensive", label: "Offensive content", hint: "Abusive or inappropriate words or photos" },
    { value: "other", label: "Other", hint: "Tell us more below" },
  ],
  note: "More detail (optional)",
  noteHint: "Up to 1,000 characters. Please do not include card or bank details.",
  email: "Your email (optional)",
  emailHint: "Only if you would like a reply. We use it for this report and nothing else.",
  trap: "Leave this empty",
  submit: "Send report",
  cancel: "Cancel and go back",
  paidLabel: "If you have already paid",
  paid: {
    heading: "If you have already paid someone",
    text: "Contact your bank straight away and tell them what happened. Then send this report so we can look at the listing.",
  },
  chooseReason: "Choose what is wrong with the listing",
  /** Our own words for a refused email or note: the API's are written for developers. */
  badEmail: "Enter a full email address, like name@example.com, or leave this empty",
  badNote: "Keep this to 1,000 characters or fewer",
  tooMany: "Too many reports, please try again later",
  sent: {
    title: "Report received",
    lede: "Thank you. Your report has been sent to our team.",
    list: [
      "We look at every report. If the listing breaks our rules we take it down.",
      "If you left an email we will only use it to reply about this report.",
      "If you have paid money to someone you now doubt, contact your bank straight away.",
    ],
    search: "Search homes",
    reported: "The listing you reported",
  },
} as const;
