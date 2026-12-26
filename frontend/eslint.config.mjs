import next from "eslint-config-next/core-web-vitals";
import typescript from "eslint-config-next/typescript";

const config = [
  ...next,
  ...typescript,
  // Mail is written by strangers. Nothing may be put on the page as HTML; the one exception is Fleur's own drawing.
  { rules: { "react/no-danger": "error" } },
  { ignores: [".next/", "out/", "next-env.d.ts"] },
];

export default config;
