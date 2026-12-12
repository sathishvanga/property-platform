import type { Config } from "tailwindcss";

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        primary: "#356AE6",
        "primary-dark": "#2450C4",
        "primary-soft": "#F1F5FE",
        navy: "#14243A",
        body: "#5B6676",
        muted: "#475467",
        line: "#D5DBE5",
        surface: "#EEF1F5",
        success: "#14683F",
        warning: "#8A5200",
      },
      fontFamily: { sans: ["Inter", "system-ui", "sans-serif"] },
      borderRadius: { card: "14px" },
    },
  },
  plugins: [],
} satisfies Config;
