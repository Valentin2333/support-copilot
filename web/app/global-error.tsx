"use client";

import { plexMono, plexSans } from "./fonts";
import "./globals.css";
import { RouteError } from "@/components/states/route-error";

/** Replaces the root layout when it fails; it brings its own document, styles and fonts. */
export default function GlobalError(props: {
  error: Error & { digest?: string };
  retry: () => void;
}) {
  return (
    <html lang="en" className={`${plexSans.variable} ${plexMono.variable}`}>
      <body>
        <title>Something went wrong · Support Copilot</title>
        <main id="main">
          <RouteError {...props} />
        </main>
      </body>
    </html>
  );
}
