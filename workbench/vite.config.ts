import { defineConfig } from "vite";
export default defineConfig({
  base: "./",
  build: {
    target: "es2022",
    modulePreload: false,
    rollupOptions: {
      output: {
        inlineDynamicImports: true,
        format: "iife",
        entryFileNames: "porcelain.js",
        assetFileNames: "[name][extname]",
      },
    },
  },
  plugins: [
    {
      name: "qrc-scripts",
      transformIndexHtml: (html) => html.replace('type="module"', "defer").replaceAll(" crossorigin", ""),
    },
  ],
});
