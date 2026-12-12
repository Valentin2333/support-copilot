import { IBM_Plex_Mono, IBM_Plex_Sans } from "next/font/google";

/** IBM Plex, self-hosted by next/font (DESIGN 7.1). Sans is one variable file. */
export const plexSans = IBM_Plex_Sans({
  subsets: ["latin", "latin-ext"],
  style: "normal",
  display: "swap",
  variable: "--font-plex-sans",
});

/** Evidence face: ids, order numbers, models, keys. Not above the fold, so not preloaded. */
export const plexMono = IBM_Plex_Mono({
  weight: ["400", "500"],
  subsets: ["latin", "latin-ext"],
  style: "normal",
  display: "swap",
  variable: "--font-plex-mono",
  preload: false,
});
