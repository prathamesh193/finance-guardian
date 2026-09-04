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
        "card-hover":
          "0 4px 12px rgba(13,27,42,0.08), 0 16px 32px -12px rgba(13,27,42,0.18)",
        drawer: "-16px 0 40px -24px rgba(13,27,42,0.35)",
        "glow-guardian": "0 0 0 3px rgba(14,124,107,0.15)",
      },
      keyframes: {
        "fade-in": {
          from: { opacity: "0", transform: "translateY(6px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
        "slide-up": {
          from: { opacity: "0", transform: "translateY(12px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
        "slide-in-right": {
          from: { transform: "translateX(100%)" },
          to: { transform: "translateX(0)" },
        },
        "pulse-dot": {
          "0%, 100%": { opacity: "1", transform: "scale(1)" },
          "50%": { opacity: "0.6", transform: "scale(1.6)" },
        },
        shimmer: {
          "0%": { backgroundPosition: "-200% 0" },
          "100%": { backgroundPosition: "200% 0" },
        },
      },
      animation: {
        "fade-in": "fade-in 0.3s ease-out both",
        "slide-up": "slide-up 0.35s ease-out both",
        "slide-in-right": "slide-in-right 0.3s ease-out both",
        "pulse-dot": "pulse-dot 2s ease-in-out infinite",
        shimmer: "shimmer 1.8s ease-in-out infinite",
      },
    },
  },
  plugins: [],
};
