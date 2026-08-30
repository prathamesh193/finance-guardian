/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      fontFamily: {
        display: ['"Space Grotesk"', "system-ui", "sans-serif"],
        sans: ['"Inter"', "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        // Cool "ledger paper" canvas + deep ink, so the accents carry meaning.
        canvas: "#F6F7F9",
        panel: "#FFFFFF",
        ink: "#0D1B2A",       // near-black slate for text
        muted: "#5B6B7B",     // secondary text
        line: "#E3E7EC",      // hairline borders
        guardian: "#0E7C6B",  // primary brand teal (the engine)
        model: "#4F46E5",     // indigo, reserved for the AI/model path
        verified: "#15803D",
        amber: "#B45309",
        withheld: "#B91C1C",
      },
      boxShadow: {
        card: "0 1px 2px rgba(13,27,42,0.04), 0 8px 24px -12px rgba(13,27,42,0.12)",
        drawer: "-16px 0 40px -24px rgba(13,27,42,0.35)",
      },
    },
  },
  plugins: [],
};
