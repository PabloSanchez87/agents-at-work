// Narrow corrections to reference/herdr-app typings, used only by the tsc step of scripts/check.sh.
// Each one is a disagreement between herdr's own typings, not a change to the API.
import type { Color } from "gpui-kit";

declare module "herdr" {
  // herdr.d.ts types theme colors as plain strings, while every gpui-kit color setter takes
  // `#${string}`; the values are hex colors ("Every theme color by name"), so name them as such.
  export function theme(): Record<string, Color>;
}
