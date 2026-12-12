import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { plexMono, plexSans } from "./fonts";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Support Copilot", template: "%s · Support Copilot" },
  description: "Review the AI's replies to your store's customer emails.",
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  colorScheme: "light",
  // Metadata cannot read CSS variables: this is the value of --p-neutral-50 (the canvas token in
  // app/globals.css). Keep the two in step.
  themeColor: "#f6f6f3",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${plexSans.variable} ${plexMono.variable}`}>
      <body>{children}</body>
    </html>
  );
}
