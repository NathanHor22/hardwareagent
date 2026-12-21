import js from "@eslint/js";
import html from "eslint-plugin-html";
import globals from "globals";

export default [
  js.configs.recommended,
  {
    files: ["scripts/guide_viewer.js", "scripts/app_shell.html"],
    plugins: {html},
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "script",
      globals: {...globals.browser, __SPEC__: "readonly", __EMBED__: "readonly"},
    },
    // The viewer's own escape() deliberately shadows the old global of that name.
    rules: {"no-redeclare": ["error", {builtinGlobals: false}]},
  },
];
