/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        afi: {
          deep: '#17598B',
          blue: '#0A6FA9',
          teal: '#2C89AA',
          cyan: '#04B4E3',
          green: '#008D36',
          orange: '#E94E1B',
          warm: '#CE651B',
          yellow: '#FFED00',
          ice: '#E6E8F0',
          mist: '#D4DFE4',
          sage: '#E3ECD6',
        },
      },
      fontFamily: {
        sans: ['Arial', 'system-ui', 'sans-serif'],
        arabic: ['"Noto Kufi Arabic"', 'Arial', 'sans-serif'],
      },
    },
  },
  plugins: [],
};
