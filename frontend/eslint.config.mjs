import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  {
    // Features talk to each other only through their public index.ts, so one track can
    // reshape its internals without breaking another track's build.
    files: ["src/**/*.{ts,tsx}"],
    rules: {
      "no-restricted-imports": [
        "error",
        {
          patterns: [
            { group: ["@/features/*/**"], message: "Import from the feature's index (@/features/<name>) instead." },
          ],
        },
      ],
    },
  },
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    ".next-qa/**",
    ".next-*/**", // extra local dev builds (EDAPTIVE_DIST_DIR)
    "public/mediapipe/**", // vendored, prebuilt camera library
    "public/face-verification/wasm/**", // copied ONNX runtime
    "out/**",
    "build/**",
    "next-env.d.ts",
    "src/contracts/generated/**",
  ]),
]);

export default eslintConfig;
