import typography from "@tailwindcss/typography";
import type { Config } from "tailwindcss";

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        hub: {
          bg: "#0b0e14",
          panel: "#111622",
          elevated: "#181f2e",
          border: "#252f45",
          accent: "#3b82f6",
          accentHover: "#2563eb",
        },
      },
    },
  },
  plugins: [typography],
} satisfies Config;
