// Lint for the browser code in web/ (pre-commit and CI's lint job; docs/AUDIT-test-lattice.md, Gate 0). One tool for both kinds of file:
// ESLint's recommended rules catch the JS mistakes a browser only reports at run time (an undefined name, an unreachable branch), and
// @html-eslint checks the page itself, including the accessibility basics (a lang, a title, alt text, labelled controls, unique ids).
// No formatting rules: the code keeps its own layout. web/vendor (three.js) is someone else's code.
import { realpathSync } from "node:fs";
import { createRequire } from "node:module";

// Resolve the plugins next to the ESLint that is running (pre-commit installs them beside it, outside this repo, where a plain `import`
// from this file would not look).
const require = createRequire(realpathSync(process.argv[1]));
const js = require("@eslint/js");
const globals = require("globals");
const html = require("@html-eslint/eslint-plugin");

export default [
  { ignores: ["web/vendor/**", ".venv/**", "mutants/**"] },
  {
    files: ["web/**/*.js"],
    ...js.configs.recommended,
    languageOptions: { ecmaVersion: 2024, sourceType: "module", globals: { ...globals.browser } },
  },
  {
    files: ["web/**/*.html"],
    ...html.configs["flat/recommended"],
    rules: {
      ...html.configs["flat/recommended"].rules,
      // Layout rules (indentation, quotes, attribute order, self-closing style) are formatting, not correctness: off.
      "@html-eslint/indent": "off",
      "@html-eslint/require-closing-tags": "off",
      "@html-eslint/no-extra-spacing-attrs": "off",
      "@html-eslint/attrs-newline": "off",
      "@html-eslint/element-newline": "off",
      "@html-eslint/quotes": "off",
      "@html-eslint/use-baseline": "off",
      // Accessibility: the static a11y lint cell of Gate 0.
      "@html-eslint/require-img-alt": "error",
      "@html-eslint/require-button-type": "error",
      "@html-eslint/no-duplicate-id": "error",
      "@html-eslint/no-accesskey-attrs": "error",
      "@html-eslint/no-positive-tabindex": "error",
      "@html-eslint/require-input-label": "error",
      "@html-eslint/no-skip-heading-levels": "error",
    },
  },
];
