/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './src/pages/**/*.{js,ts,jsx,tsx,mdx}',
    './src/components/**/*.{js,ts,jsx,tsx,mdx}',
    './src/app/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
      },
    },
  },
  plugins: [],
  safelist: [
    { pattern: /bg-(purple|blue|red|green|yellow|indigo|emerald|amber|gray|slate)-(50|100|200)/ },
    { pattern: /text-(purple|blue|red|green|yellow|indigo|emerald|amber|gray|slate)-(600|700|800)/ },
    { pattern: /border-(purple|blue|red|green|yellow|indigo|emerald|amber|gray|slate)-(200)/ },
  ],
};
