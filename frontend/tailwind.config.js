/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        // One palette per model stage, used by both the React Flow nodes and
        // the page chrome so a colour always means the same thing.
        pdm: { light: '#dbeafe', DEFAULT: '#2563eb', dark: '#1e40af' },
        ldm: { light: '#dcfce7', DEFAULT: '#16a34a', dark: '#15803d' },
        cdm: { light: '#fef3c7', DEFAULT: '#d97706', dark: '#b45309' },
      },
      fontFamily: {
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'monospace'],
      },
    },
  },
  plugins: [],
}
